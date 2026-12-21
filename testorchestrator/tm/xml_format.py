"""Hardened XML exchange parsing, schema validation and archive helpers."""

from __future__ import annotations

import io
import zipfile
from dataclasses import dataclass
from itertools import islice
from pathlib import PurePosixPath

from defusedxml import ElementTree as defused_et
from defusedxml.common import DefusedXmlException
from lxml import etree

FORMAT_PROJECT = "project"
FORMAT_SPECIFICATION = "specification"
FORMAT_REQUIREMENTS = "requirements"
FORMAT_PLANS = "plans"
FORMAT_RESULTS = "results"
FORMAT_KINDS = (FORMAT_PROJECT, FORMAT_SPECIFICATION, FORMAT_REQUIREMENTS,
                FORMAT_PLANS, FORMAT_RESULTS)

ROOTS = {
    FORMAT_PROJECT: "tm-project-exchange",
    FORMAT_SPECIFICATION: "tm-specification-exchange",
    FORMAT_REQUIREMENTS: "tm-requirements-exchange",
    FORMAT_PLANS: "tm-plan-exchange",
    FORMAT_RESULTS: "tm-results-exchange",
}
ROOT_FORMATS = {root: kind for kind, root in ROOTS.items()}

MAX_XML_BYTES = 25 * 1024 * 1024
MAX_ARCHIVE_BYTES = 64 * 1024 * 1024
MAX_ARCHIVE_MEMBER_BYTES = 32 * 1024 * 1024
MAX_ARCHIVE_TOTAL_BYTES = 256 * 1024 * 1024
MAX_ARCHIVE_MEMBERS = 2000
MAX_XML_DEPTH = 64
MAX_XML_ELEMENTS = 200000
XML_FORMAT_VERSION = "1"
XML_SCHEMA_FILENAME = "tm-xml-exchange-v1.xsd"
ARCHIVE_MEMBER_PREFIX = "archive member "


class XMLExchangeError(ValueError):
    """User-correctable XML exchange failure with source position."""

    def __init__(self, message, *, line=None, element="", errors=None):
        super().__init__(message)
        self.message = message
        self.line = line
        self.element = element or ""
        self.errors = list(errors or [])

    def located_message(self):
        parts = []
        if self.line:
            parts.append(f"line {self.line}")
        if self.element:
            parts.append(f"element <{self.element}>")
        if parts:
            return f"{' '.join(parts)}: {self.message}"
        return self.message


@dataclass
class UploadedXML:
    payload_kind: str
    xml_bytes: bytes
    original_bytes: bytes
    archive_members: tuple[str, ...] = ()


def bool_attr(element, name, default=False):
    raw = element.get(name)
    if raw is None or raw == "":
        return default
    return raw.strip().lower() in ("1", "true", "yes")


def int_attr(element, name, default=None):
    raw = element.get(name)
    if raw is None or raw == "":
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise XMLExchangeError(
            f"attribute {name} must be an integer",
            line=getattr(element, "sourceline", None),
            element=element.tag) from exc


def child_text(element, name, default=""):
    child = element.find(name)
    if child is None or child.text is None:
        return default
    return child.text


def require_attr(element, name):
    value = (element.get(name) or "").strip()
    if not value:
        raise XMLExchangeError(
            f"required attribute {name} is missing",
            line=getattr(element, "sourceline", None),
            element=element.tag)
    return value


def require_child_text(element, name):
    value = child_text(element, name).strip()
    if not value:
        raise XMLExchangeError(
            f"required element <{name}> is missing or empty",
            line=getattr(element, "sourceline", None),
            element=element.tag)
    return value


# The published schema is intentionally structural rather than a second
# business-rule engine: it fixes every container/object element, the format
# version and required identity attributes. Business rules (enum values,
# references, version contiguity, attachment checksums and conflicts) are
# validated by xml_import with line/element-bearing errors.
XML_SCHEMA = r'''<?xml version="1.0" encoding="UTF-8"?>
<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema" elementFormDefault="unqualified">
  <xs:attributeGroup name="formatAttrs">
    <xs:attribute name="version" type="xs:string" use="required" fixed="1"/>
    <xs:attribute name="exported-at" type="xs:string" use="optional"/>
    <xs:attribute name="source-project" type="xs:string" use="optional"/>
  </xs:attributeGroup>

  <xs:complexType name="textOnly" mixed="true"><xs:sequence><xs:any minOccurs="0" maxOccurs="0"/></xs:sequence></xs:complexType>
  <xs:complexType name="keywordType"><xs:attribute name="name" type="xs:string" use="required"/><xs:attribute name="description" type="xs:string" use="optional"/></xs:complexType>
  <xs:complexType name="keywordRefType"><xs:attribute name="name" type="xs:string" use="required"/></xs:complexType>
  <xs:complexType name="platformType"><xs:attribute name="name" type="xs:string" use="required"/><xs:attribute name="description" type="xs:string" use="optional"/><xs:attribute name="active" type="xs:boolean" use="optional"/></xs:complexType>
  <xs:complexType name="inventoryType"><xs:attribute name="name" type="xs:string" use="required"/><xs:attribute name="address" type="xs:string" use="optional"/><xs:attribute name="purpose" type="xs:string" use="optional"/><xs:attribute name="hardware" type="xs:string" use="optional"/><xs:attribute name="notes" type="xs:string" use="optional"/><xs:attribute name="owner" type="xs:string" use="optional"/><xs:attribute name="active" type="xs:boolean" use="optional"/></xs:complexType>
  <xs:complexType name="fieldDefinitionType"><xs:attribute name="name" type="xs:string" use="required"/><xs:attribute name="label" type="xs:string" use="optional"/><xs:attribute name="type" type="xs:string" use="optional"/><xs:attribute name="applies-to" type="xs:string" use="optional"/><xs:attribute name="required" type="xs:boolean" use="optional"/><xs:attribute name="position" type="xs:integer" use="optional"/><xs:attribute name="default" type="xs:string" use="optional"/><xs:attribute name="options" type="xs:string" use="optional"/><xs:attribute name="retired" type="xs:boolean" use="optional"/><xs:attribute name="validation-pattern" type="xs:string" use="optional"/><xs:attribute name="min-length" type="xs:integer" use="optional"/><xs:attribute name="max-length" type="xs:integer" use="optional"/><xs:attribute name="min-value" type="xs:string" use="optional"/><xs:attribute name="max-value" type="xs:string" use="optional"/><xs:attribute name="show-in-spec" type="xs:boolean" use="optional"/><xs:attribute name="show-in-execution" type="xs:boolean" use="optional"/><xs:attribute name="editable-in-execution" type="xs:boolean" use="optional"/></xs:complexType>
  <xs:complexType name="customValueType" mixed="true"><xs:sequence><xs:any minOccurs="0" maxOccurs="0"/></xs:sequence><xs:attribute name="field" type="xs:string" use="required"/></xs:complexType>
  <xs:complexType name="attachmentType"><xs:sequence><xs:element name="data" type="xs:string" minOccurs="0"/></xs:sequence><xs:attribute name="key" type="xs:string" use="optional"/><xs:attribute name="filename" type="xs:string" use="required"/><xs:attribute name="content-type" type="xs:string" use="optional"/><xs:attribute name="size" type="xs:integer" use="optional"/><xs:attribute name="checksum-sha256" type="xs:string" use="optional"/><xs:attribute name="description" type="xs:string" use="optional"/><xs:attribute name="uploaded-by" type="xs:string" use="optional"/><xs:attribute name="created-at" type="xs:string" use="optional"/><xs:attribute name="storage" type="xs:string" use="required"/><xs:attribute name="href" type="xs:string" use="optional"/></xs:complexType>
  <xs:complexType name="attachmentsType"><xs:sequence><xs:element name="attachment" type="attachmentType" minOccurs="0" maxOccurs="unbounded"/></xs:sequence></xs:complexType>
  <xs:complexType name="customValuesType"><xs:sequence><xs:element name="custom-field" type="customValueType" minOccurs="0" maxOccurs="unbounded"/></xs:sequence></xs:complexType>
  <xs:complexType name="signatureType"><xs:attribute name="meaning" type="xs:string" use="required"/><xs:attribute name="action" type="xs:string" use="required"/><xs:attribute name="signer-user-id" type="xs:integer" use="optional"/><xs:attribute name="signer-username" type="xs:string" use="required"/><xs:attribute name="signer-printed-name" type="xs:string" use="required"/><xs:attribute name="signed-at" type="xs:string" use="required"/><xs:attribute name="object-version" type="xs:string" use="optional"/><xs:attribute name="content-hash" type="xs:string" use="required"/><xs:attribute name="auth-method" type="xs:string" use="optional"/><xs:attribute name="comment" type="xs:string" use="optional"/></xs:complexType>
  <xs:complexType name="signaturesType"><xs:sequence><xs:element name="signature" type="signatureType" minOccurs="0" maxOccurs="unbounded"/></xs:sequence></xs:complexType>
  <xs:complexType name="stepType"><xs:sequence><xs:element name="action" type="xs:string"/><xs:element name="expected" type="xs:string" minOccurs="0"/><xs:element name="attachments" type="attachmentsType" minOccurs="0"/></xs:sequence><xs:attribute name="order" type="xs:integer" use="optional"/></xs:complexType>
  <xs:complexType name="scriptLinkType"><xs:attribute name="connection" type="xs:string" use="required"/><xs:attribute name="path" type="xs:string" use="required"/><xs:attribute name="ref-type" type="xs:string" use="required"/><xs:attribute name="ref-value" type="xs:string" use="required"/><xs:attribute name="automation-item" type="xs:string" use="optional"/></xs:complexType>
  <xs:complexType name="caseVersionType"><xs:sequence><xs:element name="title" type="xs:string"/><xs:element name="summary" type="xs:string" minOccurs="0"/><xs:element name="preconditions" type="xs:string" minOccurs="0"/><xs:element name="postconditions" type="xs:string" minOccurs="0"/><xs:element name="steps" minOccurs="0"><xs:complexType><xs:sequence><xs:element name="step" type="stepType" minOccurs="0" maxOccurs="unbounded"/></xs:sequence></xs:complexType></xs:element><xs:element name="keywords" minOccurs="0"><xs:complexType><xs:sequence><xs:element name="keyword-ref" type="keywordRefType" minOccurs="0" maxOccurs="unbounded"/></xs:sequence></xs:complexType></xs:element><xs:element name="script-links" minOccurs="0"><xs:complexType><xs:sequence><xs:element name="script-link" type="scriptLinkType" minOccurs="0" maxOccurs="unbounded"/></xs:sequence></xs:complexType></xs:element><xs:element name="signatures" type="signaturesType" minOccurs="0"/></xs:sequence><xs:attribute name="number" type="xs:integer" use="required"/><xs:attribute name="execution-type" type="xs:string" use="required"/><xs:attribute name="importance" type="xs:string" use="required"/><xs:attribute name="author" type="xs:string" use="optional"/><xs:attribute name="change-note" type="xs:string" use="optional"/><xs:attribute name="created-at" type="xs:string" use="optional"/></xs:complexType>
  <xs:complexType name="caseType"><xs:sequence><xs:element name="version" type="caseVersionType" maxOccurs="unbounded"/><xs:element name="custom-fields" type="customValuesType" minOccurs="0"/><xs:element name="attachments" type="attachmentsType" minOccurs="0"/></xs:sequence><xs:attribute name="identifier" type="xs:string" use="required"/><xs:attribute name="suite-key" type="xs:string" use="optional"/><xs:attribute name="status" type="xs:string" use="required"/><xs:attribute name="owner" type="xs:string" use="optional"/><xs:attribute name="estimated-minutes" type="xs:integer" use="optional"/><xs:attribute name="order" type="xs:integer" use="optional"/><xs:attribute name="current-version" type="xs:integer" use="optional"/><xs:attribute name="execution-type" type="xs:string" use="optional"/><xs:attribute name="importance" type="xs:string" use="optional"/><xs:attribute name="not-automatable" type="xs:boolean" use="optional"/><xs:attribute name="not-automatable-reason" type="xs:string" use="optional"/><xs:attribute name="created-by" type="xs:string" use="optional"/><xs:attribute name="created-at" type="xs:string" use="optional"/></xs:complexType>
  <xs:complexType name="suiteType"><xs:sequence><xs:element name="description" type="xs:string" minOccurs="0"/><xs:element name="details" type="xs:string" minOccurs="0"/><xs:element name="custom-fields" type="customValuesType" minOccurs="0"/><xs:element name="attachments" type="attachmentsType" minOccurs="0"/></xs:sequence><xs:attribute name="key" type="xs:string" use="required"/><xs:attribute name="parent-key" type="xs:string" use="optional"/><xs:attribute name="name" type="xs:string" use="required"/><xs:attribute name="order" type="xs:integer" use="optional"/></xs:complexType>
  <xs:complexType name="relationType"><xs:attribute name="type" type="xs:string" use="required"/><xs:attribute name="source" type="xs:string" use="required"/><xs:attribute name="target" type="xs:string" use="required"/></xs:complexType>
  <xs:complexType name="requirementLinkType"><xs:attribute name="requirement" type="xs:string" use="required"/><xs:attribute name="case" type="xs:string" use="required"/><xs:attribute name="requirement-version" type="xs:integer" use="required"/></xs:complexType>
  <xs:complexType name="specificationType"><xs:sequence><xs:element name="suite" type="suiteType" minOccurs="0" maxOccurs="unbounded"/><xs:element name="case" type="caseType" minOccurs="0" maxOccurs="unbounded"/><xs:element name="case-relations" minOccurs="0"><xs:complexType><xs:sequence><xs:element name="relation" type="relationType" minOccurs="0" maxOccurs="unbounded"/></xs:sequence></xs:complexType></xs:element><xs:element name="requirement-links" minOccurs="0"><xs:complexType><xs:sequence><xs:element name="link" type="requirementLinkType" minOccurs="0" maxOccurs="unbounded"/></xs:sequence></xs:complexType></xs:element></xs:sequence></xs:complexType>

  <xs:complexType name="requirementVersionType"><xs:sequence><xs:element name="title" type="xs:string"/><xs:element name="description" type="xs:string" minOccurs="0"/><xs:element name="signatures" type="signaturesType" minOccurs="0"/></xs:sequence><xs:attribute name="number" type="xs:integer" use="required"/><xs:attribute name="author" type="xs:string" use="optional"/><xs:attribute name="change-note" type="xs:string" use="optional"/><xs:attribute name="created-at" type="xs:string" use="optional"/></xs:complexType>
  <xs:complexType name="requirementType"><xs:sequence><xs:element name="version" type="requirementVersionType" maxOccurs="unbounded"/><xs:element name="keywords" minOccurs="0"><xs:complexType><xs:sequence><xs:element name="keyword-ref" type="keywordRefType" minOccurs="0" maxOccurs="unbounded"/></xs:sequence></xs:complexType></xs:element><xs:element name="custom-fields" type="customValuesType" minOccurs="0"/><xs:element name="attachments" type="attachmentsType" minOccurs="0"/></xs:sequence><xs:attribute name="identifier" type="xs:string" use="required"/><xs:attribute name="group-key" type="xs:string" use="optional"/><xs:attribute name="type" type="xs:string" use="required"/><xs:attribute name="status" type="xs:string" use="required"/><xs:attribute name="priority" type="xs:string" use="optional"/><xs:attribute name="owner" type="xs:string" use="optional"/><xs:attribute name="external-ref" type="xs:string" use="optional"/><xs:attribute name="current-version" type="xs:integer" use="optional"/><xs:attribute name="order" type="xs:integer" use="optional"/></xs:complexType>
  <xs:complexType name="groupType"><xs:attribute name="key" type="xs:string" use="required"/><xs:attribute name="parent-key" type="xs:string" use="optional"/><xs:attribute name="name" type="xs:string" use="required"/><xs:attribute name="order" type="xs:integer" use="optional"/></xs:complexType>
  <xs:complexType name="reqSpecificationType"><xs:sequence><xs:element name="scope" type="xs:string" minOccurs="0"/><xs:element name="acceptance-criteria" type="xs:string" minOccurs="0"/><xs:element name="attachments" type="attachmentsType" minOccurs="0"/><xs:element name="group" type="groupType" minOccurs="0" maxOccurs="unbounded"/><xs:element name="requirement" type="requirementType" minOccurs="0" maxOccurs="unbounded"/><xs:element name="requirement-relations" minOccurs="0"><xs:complexType><xs:sequence><xs:element name="relation" type="relationType" minOccurs="0" maxOccurs="unbounded"/></xs:sequence></xs:complexType></xs:element></xs:sequence><xs:attribute name="key" type="xs:string" use="required"/><xs:attribute name="title" type="xs:string" use="required"/><xs:attribute name="type" type="xs:string" use="required"/><xs:attribute name="status" type="xs:string" use="required"/><xs:attribute name="order" type="xs:integer" use="optional"/></xs:complexType>
  <xs:complexType name="requirementsType"><xs:sequence><xs:element name="specification" type="reqSpecificationType" minOccurs="0" maxOccurs="unbounded"/></xs:sequence></xs:complexType>

  <xs:complexType name="entryType"><xs:attribute name="case" type="xs:string" use="required"/><xs:attribute name="pinned-version" type="xs:integer" use="required"/><xs:attribute name="position" type="xs:integer" use="optional"/><xs:attribute name="urgency" type="xs:string" use="optional"/><xs:attribute name="detached" type="xs:boolean" use="optional"/></xs:complexType>
  <xs:complexType name="buildType"><xs:sequence><xs:element name="description" type="xs:string" minOccurs="0"/><xs:element name="signatures" type="signaturesType" minOccurs="0"/><xs:element name="custom-fields" type="customValuesType" minOccurs="0"/><xs:element name="attachments" type="attachmentsType" minOccurs="0"/></xs:sequence><xs:attribute name="name" type="xs:string" use="required"/><xs:attribute name="state" type="xs:string" use="required"/><xs:attribute name="release-date" type="xs:string" use="optional"/><xs:attribute name="product-version" type="xs:string" use="optional"/><xs:attribute name="carry-forward" type="xs:boolean" use="optional"/><xs:attribute name="active" type="xs:boolean" use="optional"/></xs:complexType>
  <xs:complexType name="assignmentType"><xs:attribute name="case" type="xs:string" use="required"/><xs:attribute name="build" type="xs:string" use="required"/><xs:attribute name="platform" type="xs:string" use="optional"/><xs:attribute name="user" type="xs:string" use="required"/><xs:attribute name="due-date" type="xs:string" use="optional"/><xs:attribute name="assigned-by" type="xs:string" use="optional"/></xs:complexType>
  <xs:complexType name="milestoneType"><xs:sequence><xs:element name="description" type="xs:string" minOccurs="0"/></xs:sequence><xs:attribute name="name" type="xs:string" use="required"/><xs:attribute name="target-date" type="xs:string" use="optional"/><xs:attribute name="goal-basis" type="xs:string" use="optional"/><xs:attribute name="goal-overall" type="xs:integer" use="optional"/><xs:attribute name="goal-high" type="xs:integer" use="optional"/><xs:attribute name="goal-medium" type="xs:integer" use="optional"/><xs:attribute name="goal-low" type="xs:integer" use="optional"/><xs:attribute name="position" type="xs:integer" use="optional"/></xs:complexType>
  <xs:complexType name="planType"><xs:sequence><xs:element name="description" type="xs:string" minOccurs="0"/><xs:element name="signatures" type="signaturesType" minOccurs="0"/><xs:element name="platforms" minOccurs="0"><xs:complexType><xs:sequence><xs:element name="platform-ref" minOccurs="0" maxOccurs="unbounded"><xs:complexType><xs:attribute name="name" type="xs:string" use="required"/></xs:complexType></xs:element></xs:sequence></xs:complexType></xs:element><xs:element name="entries" minOccurs="0"><xs:complexType><xs:sequence><xs:element name="entry" type="entryType" minOccurs="0" maxOccurs="unbounded"/></xs:sequence></xs:complexType></xs:element><xs:element name="builds" minOccurs="0"><xs:complexType><xs:sequence><xs:element name="build" type="buildType" minOccurs="0" maxOccurs="unbounded"/></xs:sequence></xs:complexType></xs:element><xs:element name="assignments" minOccurs="0"><xs:complexType><xs:sequence><xs:element name="assignment" type="assignmentType" minOccurs="0" maxOccurs="unbounded"/></xs:sequence></xs:complexType></xs:element><xs:element name="milestones" minOccurs="0"><xs:complexType><xs:sequence><xs:element name="milestone" type="milestoneType" minOccurs="0" maxOccurs="unbounded"/></xs:sequence></xs:complexType></xs:element><xs:element name="custom-fields" type="customValuesType" minOccurs="0"/><xs:element name="attachments" type="attachmentsType" minOccurs="0"/></xs:sequence><xs:attribute name="identifier" type="xs:string" use="required"/><xs:attribute name="name" type="xs:string" use="required"/><xs:attribute name="status" type="xs:string" use="required"/><xs:attribute name="planned-start" type="xs:string" use="optional"/><xs:attribute name="planned-end" type="xs:string" use="optional"/><xs:attribute name="owner" type="xs:string" use="optional"/><xs:attribute name="auto-adopt" type="xs:boolean" use="optional"/><xs:attribute name="created-by" type="xs:string" use="optional"/><xs:attribute name="created-at" type="xs:string" use="optional"/></xs:complexType>
  <xs:complexType name="plansType"><xs:sequence><xs:element name="plan" type="planType" minOccurs="0" maxOccurs="unbounded"/></xs:sequence></xs:complexType>

  <xs:complexType name="resultStepType"><xs:sequence><xs:element name="actual" type="xs:string" minOccurs="0"/><xs:element name="attachments" type="attachmentsType" minOccurs="0"/></xs:sequence><xs:attribute name="position" type="xs:integer" use="required"/><xs:attribute name="status" type="xs:string" use="optional"/></xs:complexType>
  <xs:complexType name="resultType"><xs:sequence><xs:element name="notes" type="xs:string" minOccurs="0"/><xs:element name="steps" minOccurs="0"><xs:complexType><xs:sequence><xs:element name="step" type="resultStepType" minOccurs="0" maxOccurs="unbounded"/></xs:sequence></xs:complexType></xs:element><xs:element name="signatures" type="signaturesType" minOccurs="0"/><xs:element name="custom-fields" type="customValuesType" minOccurs="0"/><xs:element name="attachments" type="attachmentsType" minOccurs="0"/></xs:sequence><xs:attribute name="case" type="xs:string" use="required"/><xs:attribute name="plan" type="xs:string" use="required"/><xs:attribute name="build" type="xs:string" use="required"/><xs:attribute name="platform" type="xs:string" use="optional"/><xs:attribute name="case-version" type="xs:integer" use="optional"/><xs:attribute name="status" type="xs:string" use="required"/><xs:attribute name="origin" type="xs:string" use="optional"/><xs:attribute name="executor" type="xs:string" use="required"/><xs:attribute name="executed-at" type="xs:string" use="required"/><xs:attribute name="duration-seconds" type="xs:integer" use="optional"/><xs:attribute name="corrections" type="xs:integer" use="optional"/><xs:attribute name="inventory-item" type="xs:string" use="optional"/></xs:complexType>
  <xs:complexType name="resultsType"><xs:sequence><xs:element name="result" type="resultType" minOccurs="0" maxOccurs="unbounded"/></xs:sequence></xs:complexType>

  <xs:complexType name="supportingType"><xs:choice minOccurs="0" maxOccurs="unbounded"><xs:element name="keywords"><xs:complexType><xs:sequence><xs:element name="keyword" type="keywordType" minOccurs="0" maxOccurs="unbounded"/></xs:sequence></xs:complexType></xs:element><xs:element name="platforms"><xs:complexType><xs:sequence><xs:element name="platform" type="platformType" minOccurs="0" maxOccurs="unbounded"/></xs:sequence></xs:complexType></xs:element><xs:element name="inventory-items"><xs:complexType><xs:sequence><xs:element name="item" type="inventoryType" minOccurs="0" maxOccurs="unbounded"/></xs:sequence></xs:complexType></xs:element><xs:element name="custom-field-definitions"><xs:complexType><xs:sequence><xs:element name="field" type="fieldDefinitionType" minOccurs="0" maxOccurs="unbounded"/></xs:sequence></xs:complexType></xs:element></xs:choice></xs:complexType>

  <xs:element name="tm-project-exchange"><xs:complexType><xs:sequence><xs:element name="keywords" minOccurs="0"><xs:complexType><xs:sequence><xs:element name="keyword" type="keywordType" minOccurs="0" maxOccurs="unbounded"/></xs:sequence></xs:complexType></xs:element><xs:element name="platforms" minOccurs="0"><xs:complexType><xs:sequence><xs:element name="platform" type="platformType" minOccurs="0" maxOccurs="unbounded"/></xs:sequence></xs:complexType></xs:element><xs:element name="inventory-items" minOccurs="0"><xs:complexType><xs:sequence><xs:element name="item" type="inventoryType" minOccurs="0" maxOccurs="unbounded"/></xs:sequence></xs:complexType></xs:element><xs:element name="custom-field-definitions" minOccurs="0"><xs:complexType><xs:sequence><xs:element name="field" type="fieldDefinitionType" minOccurs="0" maxOccurs="unbounded"/></xs:sequence></xs:complexType></xs:element><xs:element name="specification" type="specificationType" minOccurs="0"/><xs:element name="requirement-specifications" type="requirementsType" minOccurs="0"/><xs:element name="plans" type="plansType" minOccurs="0"/><xs:element name="execution-results" type="resultsType" minOccurs="0"/></xs:sequence><xs:attributeGroup ref="formatAttrs"/></xs:complexType></xs:element>
  <xs:element name="tm-specification-exchange"><xs:complexType><xs:sequence><xs:element name="keywords" minOccurs="0"><xs:complexType><xs:sequence><xs:element name="keyword" type="keywordType" minOccurs="0" maxOccurs="unbounded"/></xs:sequence></xs:complexType></xs:element><xs:element name="custom-field-definitions" minOccurs="0"><xs:complexType><xs:sequence><xs:element name="field" type="fieldDefinitionType" minOccurs="0" maxOccurs="unbounded"/></xs:sequence></xs:complexType></xs:element><xs:element name="specification" type="specificationType"/></xs:sequence><xs:attributeGroup ref="formatAttrs"/></xs:complexType></xs:element>
  <xs:element name="tm-requirements-exchange"><xs:complexType><xs:sequence><xs:element name="keywords" minOccurs="0"><xs:complexType><xs:sequence><xs:element name="keyword" type="keywordType" minOccurs="0" maxOccurs="unbounded"/></xs:sequence></xs:complexType></xs:element><xs:element name="custom-field-definitions" minOccurs="0"><xs:complexType><xs:sequence><xs:element name="field" type="fieldDefinitionType" minOccurs="0" maxOccurs="unbounded"/></xs:sequence></xs:complexType></xs:element><xs:element name="requirement-specifications" type="requirementsType"/></xs:sequence><xs:attributeGroup ref="formatAttrs"/></xs:complexType></xs:element>
  <xs:element name="tm-plan-exchange"><xs:complexType><xs:sequence><xs:element name="platforms" minOccurs="0"><xs:complexType><xs:sequence><xs:element name="platform" type="platformType" minOccurs="0" maxOccurs="unbounded"/></xs:sequence></xs:complexType></xs:element><xs:element name="custom-field-definitions" minOccurs="0"><xs:complexType><xs:sequence><xs:element name="field" type="fieldDefinitionType" minOccurs="0" maxOccurs="unbounded"/></xs:sequence></xs:complexType></xs:element><xs:element name="plans" type="plansType"/></xs:sequence><xs:attributeGroup ref="formatAttrs"/></xs:complexType></xs:element>
  <xs:element name="tm-results-exchange"><xs:complexType><xs:sequence><xs:element name="inventory-items" minOccurs="0"><xs:complexType><xs:sequence><xs:element name="item" type="inventoryType" minOccurs="0" maxOccurs="unbounded"/></xs:sequence></xs:complexType></xs:element><xs:element name="execution-results" type="resultsType"/></xs:sequence><xs:attributeGroup ref="formatAttrs"/></xs:complexType></xs:element>
</xs:schema>
'''

_SCHEMA_CACHE = None


def xml_schema():
    global _SCHEMA_CACHE
    if _SCHEMA_CACHE is None:
        _SCHEMA_CACHE = etree.XMLSchema(etree.XML(XML_SCHEMA.encode()))
    return _SCHEMA_CACHE


def schema_bytes():
    return XML_SCHEMA.encode("utf-8")


def _reject_dtd_or_entities(xml_bytes):
    try:
        root = defused_et.fromstring(xml_bytes, forbid_dtd=True)
    except DefusedXmlException as exc:
        raise XMLExchangeError(
            f"unsafe XML rejected: {exc}") from exc
    except Exception as exc:
        # ElementTree ParseError carries a line/column position in its text;
        # lxml below is not reached for malformed input, so expose the exact
        # parser position where available.
        line = getattr(exc, "position", (None, None))[0]
        raise XMLExchangeError(f"XML is not well-formed: {exc}",
                               line=line) from exc
    count = 0
    max_depth = 0
    stack = [(root, 1)]
    while stack:
        node, depth = stack.pop()
        count += 1
        max_depth = max(max_depth, depth)
        if count > MAX_XML_ELEMENTS:
            raise XMLExchangeError(
                f"XML exceeds the element-count limit of {MAX_XML_ELEMENTS}")
        if depth > MAX_XML_DEPTH:
            raise XMLExchangeError(
                f"XML exceeds the nesting-depth limit of {MAX_XML_DEPTH}",
                element=node.tag)
        stack.extend((child, depth + 1) for child in node)


def _secure_lxml_parse(xml_bytes):
    parser = etree.XMLParser(resolve_entities=False, no_network=True,
                             load_dtd=False, dtd_validation=False,
                             recover=False, huge_tree=False)
    try:
        return etree.fromstring(xml_bytes, parser=parser)
    except etree.XMLSyntaxError as exc:
        raise XMLExchangeError(
            f"XML is not well-formed: {exc.msg}", line=exc.lineno) from exc


def _schema_error_details(schema):
    details = []
    for error in islice(schema.error_log, 8):
        element = getattr(error, "path", "") or ""
        if element.startswith("/"):
            element = element.rsplit("/", 1)[-1]
        details.append({"line": error.line, "element": element,
                        "message": error.message})
    return details


def validate_schema(root):
    schema = xml_schema()
    if schema.validate(root):
        return
    details = _schema_error_details(schema)
    first = details[0] if details else {}
    raise XMLExchangeError(
        "XML does not validate against the published exchange schema: "
        + (first.get("message") or "unknown schema error"),
        line=first.get("line"), element=first.get("element"),
        errors=details)


def parse_hardened_xml(xml_bytes):
    """Hardened parser for arbitrary XML input, without exchange-root checks."""
    if len(xml_bytes) > MAX_XML_BYTES:
        raise XMLExchangeError(
            f"XML exceeds the size limit of {MAX_XML_BYTES // (1024 * 1024)} MiB")
    _reject_dtd_or_entities(xml_bytes)
    return _secure_lxml_parse(xml_bytes)


def parse_exchange_xml(xml_bytes, *, validate=True):
    """Hardened XCH-03 parse plus XCH-02 schema validation."""
    root = parse_hardened_xml(xml_bytes)
    if root.tag not in ROOT_FORMATS:
        raise XMLExchangeError(
            "unsupported XML exchange root element",
            line=getattr(root, "sourceline", None), element=str(root.tag))
    if validate:
        validate_schema(root)
    return root


def format_of_root(root):
    return ROOT_FORMATS.get(root.tag, "")


def _zip_pathsafe(name):
    path = PurePosixPath(name)
    if path.is_absolute() or ".." in path.parts or not name or name.endswith("/"):
        return False
    return True


def _read_zip_member(archive, info, limit):
    with archive.open(info) as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise XMLExchangeError(
            f"{ARCHIVE_MEMBER_PREFIX}{info.filename} exceeds its size limit")
    return data


def _validate_zip_member(info, seen_names, total):
    if info.filename in seen_names:
        raise XMLExchangeError(
            f"archive member name is duplicated: {info.filename}")
    if not _zip_pathsafe(info.filename):
        raise XMLExchangeError(
            f"archive member path is unsafe: {info.filename}")
    if info.flag_bits & 0x1:
        raise XMLExchangeError(
            f"encrypted archive member is not supported: {info.filename}")
    if info.file_size > MAX_ARCHIVE_MEMBER_BYTES:
        raise XMLExchangeError(
            f"{ARCHIVE_MEMBER_PREFIX}{info.filename} exceeds the member size limit")
    total += info.file_size
    if total > MAX_ARCHIVE_TOTAL_BYTES:
        raise XMLExchangeError(
            "archive exceeds the total uncompressed size limit")
    seen_names.add(info.filename)
    return total


def _exchange_member(infos):
    xml_candidates = [info for info in infos
                      if info.filename.lower().endswith(".xml")
                      and not info.filename.startswith("attachments/")]
    exchange = next((info for info in xml_candidates
                     if PurePosixPath(info.filename).name == "exchange.xml"), None)
    if exchange is None and len(xml_candidates) == 1:
        exchange = xml_candidates[0]
    if exchange is None:
        raise XMLExchangeError(
            "archive must contain exactly one exchange XML document (exchange.xml)")
    return exchange


def inspect_zip_payload(payload):
    if len(payload) > MAX_ARCHIVE_BYTES:
        raise XMLExchangeError(
            f"archive exceeds the size limit of {MAX_ARCHIVE_BYTES // (1024 * 1024)} MiB")
    try:
        archive = zipfile.ZipFile(io.BytesIO(payload))
    except zipfile.BadZipFile as exc:
        raise XMLExchangeError("the uploaded archive is not a valid zip file") from exc
    infos = [info for info in archive.infolist() if not info.is_dir()]
    if len(infos) > MAX_ARCHIVE_MEMBERS:
        raise XMLExchangeError(
            f"archive exceeds the member-count limit of {MAX_ARCHIVE_MEMBERS}")
    total = 0
    seen_names = set()
    for info in infos:
        total = _validate_zip_member(info, seen_names, total)
    exchange = _exchange_member(infos)
    xml_bytes = _read_zip_member(archive, exchange, MAX_XML_BYTES)
    return UploadedXML("zip", xml_bytes, payload, tuple(sorted(seen_names)))


def read_xml_upload(payload, filename=""):
    """Read a plain XML upload or a safe zip archive with exchange.xml."""
    if not payload:
        raise XMLExchangeError("the uploaded XML file is empty")
    if payload.startswith(b"PK\x03\x04") or (filename or "").lower().endswith(".zip"):
        return inspect_zip_payload(payload)
    if len(payload) > MAX_XML_BYTES:
        raise XMLExchangeError(
            f"XML exceeds the size limit of {MAX_XML_BYTES // (1024 * 1024)} MiB")
    return UploadedXML("xml", payload, payload, ())


def archive_member_bytes(archive_bytes, member_name, expected_size=None):
    """Read one already whitelisted archive member with zip-bomb limits."""
    if not _zip_pathsafe(member_name):
        raise XMLExchangeError(f"archive member path is unsafe: {member_name}")
    try:
        archive = zipfile.ZipFile(io.BytesIO(archive_bytes))
        info = archive.getinfo(member_name)
    except (KeyError, zipfile.BadZipFile) as exc:
        raise XMLExchangeError(
            f"referenced archive member is missing: {member_name}") from exc
    if info.file_size > MAX_ARCHIVE_MEMBER_BYTES:
        raise XMLExchangeError(
            f"{ARCHIVE_MEMBER_PREFIX}{member_name} exceeds the member size limit")
    data = _read_zip_member(archive, info, MAX_ARCHIVE_MEMBER_BYTES)
    if expected_size is not None and len(data) != expected_size:
        raise XMLExchangeError(
            f"{ARCHIVE_MEMBER_PREFIX}{member_name} size does not match the XML metadata")
    return data


def build_exchange_archive(xml_bytes, files):
    """Build the XCH-05 zip form: exchange.xml plus attachment payload files."""
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED,
                         compresslevel=6) as archive:
        archive.writestr("exchange.xml", xml_bytes)
        for name, data in files:
            if not _zip_pathsafe(name):
                continue
            archive.writestr(name, data)
    return output.getvalue()


def serialize_xml(root):
    return etree.tostring(root, encoding="utf-8", xml_declaration=True,
                          pretty_print=True)
