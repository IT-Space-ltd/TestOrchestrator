"""Foreign-XML mapping profiles and safe structural transformation (XCH-07)."""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone

from lxml import etree

from .xml_format import (ROOTS, XMLExchangeError, XML_FORMAT_VERSION,
                         parse_exchange_xml, serialize_xml)
from .xml_models import (PROFILE_CASES, PROFILE_REQUIREMENTS, PROFILE_RESULTS,
                         PROFILE_TARGET_TYPES)

_PATH_SEGMENT = r"[A-Za-z_][A-Za-z0-9_.-]*"
_PATH_RE = re.compile(
    rf"^(?:\.?//)?{_PATH_SEGMENT}(?:/{_PATH_SEGMENT})*(?:/@[A-Za-z_][A-Za-z0-9_.-]*)?$|^@[A-Za-z_][A-Za-z0-9_.-]*$")

CASE_FIELDS = {
    "identifier", "suite", "title", "summary", "preconditions",
    "postconditions", "steps", "importance", "execution_type", "owner",
    "estimated_minutes", "keywords", "status",
}
REQUIREMENT_FIELDS = {
    "identifier", "title", "description", "type", "status", "priority",
    "owner", "external_ref", "group", "keywords",
}
RESULT_FIELDS = {
    "case_identifier", "plan", "build", "platform", "status", "executed_at",
    "executor", "notes", "duration_seconds", "case_version",
}
PROFILE_FIELDS = {
    PROFILE_CASES: CASE_FIELDS,
    PROFILE_REQUIREMENTS: REQUIREMENT_FIELDS,
    PROFILE_RESULTS: RESULT_FIELDS,
}


def valid_element_path(path, *, allow_attribute=True):
    path = (path or "").strip()
    if not path or len(path) > 500:
        return False
    if not allow_attribute and "@" in path:
        return False
    return bool(_PATH_RE.match(path))


def _raw_mapping_object(value):
    if isinstance(value, str):
        try:
            value = json.loads(value or "{}")
        except json.JSONDecodeError as exc:
            raise XMLExchangeError(
                f"field mapping JSON is invalid at line {exc.lineno}: {exc.msg}") from exc
    if not isinstance(value, dict):
        raise XMLExchangeError("field mapping must be a JSON object")
    return value


def _validated_mapping_entries(raw_mapping, target_type):
    allowed = PROFILE_FIELDS[target_type]
    mapping = {}
    for raw_key, raw_value in raw_mapping.items():
        key = str(raw_key).strip()
        if key not in allowed:
            raise XMLExchangeError(
                f"field mapping key is not available for {target_type}: {key}")
        value = str(raw_value or "").strip()
        if not valid_element_path(value):
            raise XMLExchangeError(
                f"field mapping path for {key} is not a safe element/attribute path")
        mapping[key] = value
    return mapping


def _require_mapping_key(mapping, target_type):
    required = {
        PROFILE_CASES: ("title",),
        PROFILE_REQUIREMENTS: ("title",),
        PROFILE_RESULTS: ("case_identifier", "plan", "build"),
    }[target_type]
    missing = [key for key in required if key not in mapping]
    if missing:
        raise XMLExchangeError(
            "field mapping must include the required product field "
            + missing[0])


def validate_mapping_profile_payload(data):
    """Validate profile form/API data; raises XMLExchangeError."""
    name = (data.get("name") or "").strip()[:128]
    if not name:
        raise XMLExchangeError("mapping profile name is required")
    target_type = (data.get("target_type") or PROFILE_CASES).strip()
    if target_type not in PROFILE_TARGET_TYPES:
        raise XMLExchangeError("mapping profile target type is invalid")
    item_element = (data.get("item_element") or "").strip()
    if not valid_element_path(item_element, allow_attribute=False):
        raise XMLExchangeError(
            "item element must be a safe element path such as //testcase or tests/case")
    mapping = _validated_mapping_entries(
        _raw_mapping_object(data.get("mapping_json", {})), target_type)
    _require_mapping_key(mapping, target_type)
    return {"name": name, "target_type": target_type,
            "item_element": item_element,
            "mapping_json": json.dumps(mapping, sort_keys=True,
                                       separators=(",", ":")),
            "description": (data.get("description") or "")[:4000]}


def profile_json(row):
    try:
        mapping = json.loads(row.mapping_json or "{}")
    except json.JSONDecodeError:
        mapping = {}
    return {"id": row.id, "project_id": row.project_id, "name": row.name,
            "target_type": row.target_type, "item_element": row.item_element,
            "mapping": mapping, "description": row.description,
            "created_by": row.created_by,
            "created_at": row.created_at.isoformat() if row.created_at else None,
            "updated_at": row.updated_at.isoformat() if row.updated_at else None}


def _split_path(path):
    path = (path or "").strip()
    descendant = False
    if path.startswith(".//"):
        descendant = True
        path = path[3:]
    elif path.startswith("//"):
        descendant = True
        path = path[2:]
    elif path.startswith("./"):
        path = path[2:]
    return descendant, [part for part in path.split("/") if part and part != "."]


def _children_named(element, name):
    return [child for child in element if child.tag == name]


def _initial_selection(context, descendant, parts):
    if not descendant:
        return [context], parts
    # ``//a/b`` means any descendant ``a`` followed by its child ``b``.
    # Only the first segment is a descendant search; subsequent segments
    # remain strict child steps. This deliberately small language gives
    # useful export mappings without executing arbitrary XPath.
    return list(context.iter(parts[0])), parts[1:]


def _select_step(current, part, include_self):
    following = []
    for node in current:
        if include_self and node.tag == part:
            following.append(node)
        following.extend(_children_named(node, part))
    return following


def _select_elements(context, path):
    if not path or path.startswith("@"):
        return []
    path_without_attr = path.rsplit("/@", 1)[0] if "/@" in path else path
    descendant, parts = _split_path(path_without_attr)
    if not parts:
        return []
    current, parts = _initial_selection(context, descendant, parts)
    for index, part in enumerate(parts):
        include_self = not descendant and index == 0
        current = _select_step(current, part, include_self)
        if not current:
            break
    return current


def _select_text(context, path):
    path = (path or "").strip()
    if not path:
        return ""
    if path.startswith("@"):
        return context.get(path[1:], "").strip()
    attribute = None
    element_path = path
    if "/@" in path:
        element_path, attribute = path.rsplit("/@", 1)
    elements = _select_elements(context, element_path)
    if not elements:
        return ""
    element = elements[0]
    if attribute:
        return element.get(attribute, "").strip()
    return " ".join(part.strip() for part in element.itertext() if part.strip())


def _sub(parent, tag, text="", **attrs):
    element = etree.SubElement(parent, tag)
    for key, value in attrs.items():
        if value not in (None, ""):
            element.set(key.replace("_", "-"), str(value))
    if text not in (None, ""):
        element.text = str(text)
    return element


def _value(item, mapping, key, default=""):
    path = mapping.get(key)
    if not path:
        return default
    return _select_text(item, path) or default


def _foreign_items(root, profile):
    items = _select_elements(root, profile.item_element)
    if not items:
        raise XMLExchangeError(
            "foreign XML contains no elements at the profile item path",
            element=profile.item_element)
    return items


def _mapping(profile):
    try:
        return json.loads(profile.mapping_json or "{}")
    except json.JSONDecodeError as exc:
        raise XMLExchangeError("mapping profile JSON is corrupt") from exc


def _add_foreign_steps(version_element, text):
    steps_element = etree.SubElement(version_element, "steps")
    for index, line in enumerate((text or "").splitlines()):
        if not line.strip():
            continue
        action, separator, expected = line.partition("|")
        step = etree.SubElement(steps_element, "step")
        step.set("order", str(index))
        _sub(step, "action", action.strip())
        _sub(step, "expected", expected.strip() if separator else "")


XML_IMPORT_AUTHOR = "xml-import"


def _mapped_keywords(item, mapping):
    return [part.strip() for part in _value(
        item, mapping, "keywords").split(",") if part.strip()][:80]


def _append_keyword_refs(parent, item, mapping):
    keywords = _mapped_keywords(item, mapping)
    if not keywords:
        return
    container = etree.SubElement(parent, "keywords")
    for name in keywords:
        _sub(container, "keyword-ref", name=name[:128])


def _foreign_suite_keys(items, mapping):
    keys = {}
    for item in items:
        suite_name = _value(item, mapping, "suite")
        if suite_name and suite_name not in keys:
            keys[suite_name] = f"foreign-suite-{len(keys) + 1}"
    return keys


def _append_foreign_suites(spec, suite_keys):
    for suite_name, key in suite_keys.items():
        suite = etree.SubElement(spec, "suite")
        suite.set("key", key)
        suite.set("name", suite_name[:255])
        _sub(suite, "description", "")
        _sub(suite, "details", "")


def _append_foreign_case(spec, item, mapping, suite_keys, index):
    title = _value(item, mapping, "title")
    if not title:
        raise XMLExchangeError(
            f"foreign case row {index} has no title at the mapped path")
    identifier = _value(item, mapping, "identifier",
                        f"FOREIGN-TC-{index:04d}")[:32]
    case = etree.SubElement(spec, "case")
    case.set("identifier", identifier)
    suite_name = _value(item, mapping, "suite")
    if suite_name in suite_keys:
        case.set("suite-key", suite_keys[suite_name])
    case.set("status", _value(item, mapping, "status", "draft") or "draft")
    case.set("owner", _value(item, mapping, "owner"))
    estimated = _value(item, mapping, "estimated_minutes")
    if estimated:
        case.set("estimated-minutes", estimated)
    version = etree.SubElement(case, "version")
    version.set("number", "1")
    version.set("execution-type",
                _value(item, mapping, "execution_type", "manual") or "manual")
    version.set("importance",
                _value(item, mapping, "importance", "medium") or "medium")
    version.set("author", XML_IMPORT_AUTHOR)
    version.set("change-note", "foreign XML import")
    _sub(version, "title", title)
    _sub(version, "summary", _value(item, mapping, "summary"))
    _sub(version, "preconditions", _value(item, mapping, "preconditions"))
    _sub(version, "postconditions", _value(item, mapping, "postconditions"))
    _add_foreign_steps(version, _value(item, mapping, "steps"))
    _append_keyword_refs(version, item, mapping)


def _transform_cases(foreign_root, profile, mapping):
    root = etree.Element(ROOTS["specification"])
    root.set("version", XML_FORMAT_VERSION)
    spec = etree.SubElement(root, "specification")
    items = _foreign_items(foreign_root, profile)
    suite_keys = _foreign_suite_keys(items, mapping)
    _append_foreign_suites(spec, suite_keys)
    for index, item in enumerate(items, start=1):
        _append_foreign_case(spec, item, mapping, suite_keys, index)
    return root


def _foreign_group_keys(items, mapping):
    keys = {}
    for item in items:
        group_name = _value(item, mapping, "group")
        if group_name and group_name not in keys:
            keys[group_name] = f"foreign-group-{len(keys) + 1}"
    return keys


def _append_foreign_groups(spec, group_keys):
    for group_name, key in group_keys.items():
        group = etree.SubElement(spec, "group")
        group.set("key", key)
        group.set("name", group_name[:255])


def _append_foreign_requirement(spec, item, mapping, group_keys, index):
    title = _value(item, mapping, "title")
    if not title:
        raise XMLExchangeError(
            f"foreign requirement row {index} has no title at the mapped path")
    requirement = etree.SubElement(spec, "requirement")
    requirement.set("identifier", _value(
        item, mapping, "identifier", f"FOREIGN-REQ-{index:04d}")[:32])
    group_name = _value(item, mapping, "group")
    if group_name in group_keys:
        requirement.set("group-key", group_keys[group_name])
    requirement.set("type", _value(item, mapping, "type", "functional") or "functional")
    requirement.set("status", _value(item, mapping, "status", "draft") or "draft")
    requirement.set("priority", _value(item, mapping, "priority", "medium") or "medium")
    requirement.set("owner", _value(item, mapping, "owner"))
    requirement.set("external-ref", _value(item, mapping, "external_ref"))
    version = etree.SubElement(requirement, "version")
    version.set("number", "1")
    version.set("author", XML_IMPORT_AUTHOR)
    version.set("change-note", "foreign XML import")
    _sub(version, "title", title)
    _sub(version, "description", _value(item, mapping, "description"))
    _append_keyword_refs(requirement, item, mapping)


def _transform_requirements(foreign_root, profile, mapping):
    root = etree.Element(ROOTS["requirements"])
    root.set("version", XML_FORMAT_VERSION)
    container = etree.SubElement(root, "requirement-specifications")
    spec = etree.SubElement(container, "specification")
    spec.set("key", "foreign-specification")
    spec.set("title", "Imported requirements")
    spec.set("type", "functional")
    spec.set("status", "draft")
    _sub(spec, "scope", "Imported through a foreign XML mapping profile")
    items = _foreign_items(foreign_root, profile)
    group_keys = _foreign_group_keys(items, mapping)
    _append_foreign_groups(spec, group_keys)
    for index, item in enumerate(items, start=1):
        _append_foreign_requirement(spec, item, mapping, group_keys, index)
    return root

def _required_result_values(item, mapping, index):
    case_identifier = _value(item, mapping, "case_identifier")
    plan = _value(item, mapping, "plan")
    build = _value(item, mapping, "build")
    if not case_identifier or not plan or not build:
        raise XMLExchangeError(
            f"foreign result row {index} requires mapped case_identifier, plan and build")
    return case_identifier, plan, build


def _set_optional_result_attributes(result, item, mapping):
    duration = _value(item, mapping, "duration_seconds")
    if duration:
        result.set("duration-seconds", duration)
    case_version = _value(item, mapping, "case_version")
    if case_version:
        result.set("case-version", case_version)


def _append_foreign_result(container, item, mapping, index, now):
    case_identifier, plan, build = _required_result_values(item, mapping, index)
    result = etree.SubElement(container, "result")
    result.set("case", case_identifier)
    result.set("plan", plan)
    result.set("build", build)
    result.set("platform", _value(item, mapping, "platform"))
    result.set("status", _value(item, mapping, "status", "passed") or "passed")
    result.set("executor", _value(item, mapping, "executor", XML_IMPORT_AUTHOR) or XML_IMPORT_AUTHOR)
    result.set("executed-at", _value(item, mapping, "executed_at", now) or now)
    _set_optional_result_attributes(result, item, mapping)
    _sub(result, "notes", _value(item, mapping, "notes"))


def _transform_results(foreign_root, profile, mapping):
    root = etree.Element(ROOTS["results"])
    root.set("version", XML_FORMAT_VERSION)
    container = etree.SubElement(root, "execution-results")
    now = datetime.now(timezone.utc).isoformat()
    for index, item in enumerate(_foreign_items(foreign_root, profile), start=1):
        _append_foreign_result(container, item, mapping, index, now)
    return root


def transform_foreign_xml(xml_bytes, profile):
    """Transform foreign XML to canonical form, then schema-validate it.

    Parsing of the foreign input uses the same hardening and limits as the
    canonical format. Profile paths are restricted simple element/attribute
    paths, never arbitrary XPath expressions.
    """
    from .xml_format import parse_hardened_xml
    foreign_root = parse_hardened_xml(xml_bytes)
    mapping = _mapping(profile)
    if profile.target_type == PROFILE_CASES:
        canonical = _transform_cases(foreign_root, profile, mapping)
    elif profile.target_type == PROFILE_REQUIREMENTS:
        canonical = _transform_requirements(foreign_root, profile, mapping)
    elif profile.target_type == PROFILE_RESULTS:
        canonical = _transform_results(foreign_root, profile, mapping)
    else:
        raise XMLExchangeError("mapping profile target type is invalid")
    xml = serialize_xml(canonical)
    parse_exchange_xml(xml)
    return xml
