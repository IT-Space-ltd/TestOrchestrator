"""Test case relation services (Delta2 REL-01..08).

The browser, REST API, copy engine and execution enforcement share these
predicates so direction, inverse labels and cycle rejection cannot drift.
"""

from __future__ import annotations

from collections import defaultdict, deque

from ..extensions import db
from .exec_models import TMResultStatus, current_result_in_build
from .models import TMCaseRelationType, TMTestCase, TMTestCaseRelation

CYCLICAL_RELATION_TYPES = {
    TMCaseRelationType.DEPENDS_ON, TMCaseRelationType.BLOCKS}
SYMMETRIC_RELATION_TYPES = {
    TMCaseRelationType.RELATED_TO, TMCaseRelationType.DUPLICATE_OF}


class RelationError(ValueError):
    """User-correctable relation validation failure."""

    def __init__(self, message, *, chain=None):
        super().__init__(message)
        self.message = message
        self.chain = chain or []


def relation_type_value(value) -> TMCaseRelationType:
    if isinstance(value, TMCaseRelationType):
        return value
    normalized = str(value or "").strip().lower().replace("-", "_").replace(" ", "_")
    try:
        return TMCaseRelationType(normalized)
    except ValueError as exc:
        raise RelationError("Unknown relation type.") from exc


def dependency_edge(relation_type, source_case_id, target_case_id):
    """Normalize depends-on/blocks to ``(dependent, prerequisite)``.

    ``A depends_on B`` means A is the dependent. ``A blocks B`` means B is
    the dependent because A is its prerequisite. Cycles in this normalized
    graph are circular prerequisites regardless of which UI type created
    each edge.
    """
    if relation_type == TMCaseRelationType.DEPENDS_ON:
        return source_case_id, target_case_id
    if relation_type == TMCaseRelationType.BLOCKS:
        return target_case_id, source_case_id
    return None


def _dependency_edges(project_id):
    rows = TMTestCaseRelation.query.filter(
        TMTestCaseRelation.project_id == project_id,
        TMTestCaseRelation.relation_type.in_(list(CYCLICAL_RELATION_TYPES))).all()
    edges = []
    for row in rows:
        edge = dependency_edge(row.relation_type, row.case_id,
                               row.related_case_id)
        if edge is not None:
            edges.append(edge)
    return edges


def _dependency_path(project_id, start, goal):
    """Return one existing dependent->prerequisite path start..goal, or None."""
    if start == goal:
        return [start]
    adjacency = defaultdict(list)
    for dependent, prerequisite in _dependency_edges(project_id):
        adjacency[dependent].append(prerequisite)
    queue = deque([start])
    parents = {start: None}
    while queue:
        node = queue.popleft()
        for nxt in adjacency.get(node, []):
            if nxt in parents:
                continue
            parents[nxt] = node
            if nxt == goal:
                path = [goal]
                cursor = node
                while cursor is not None:
                    path.append(cursor)
                    cursor = parents[cursor]
                return list(reversed(path))
            queue.append(nxt)
    return None


def _identifiers_for(case_ids):
    rows = TMTestCase.query.filter(TMTestCase.id.in_(case_ids)).all()
    by_id = {row.id: row.identifier for row in rows}
    return [by_id.get(case_id, case_id[:8]) for case_id in case_ids]


def find_duplicate_relation(project_id, case_id, other_id, relation_type):
    duplicate = TMTestCaseRelation.query.filter_by(
        project_id=project_id, case_id=case_id, related_case_id=other_id,
        relation_type=relation_type).first()
    if duplicate is None and relation_type in SYMMETRIC_RELATION_TYPES:
        duplicate = TMTestCaseRelation.query.filter_by(
            project_id=project_id, case_id=other_id, related_case_id=case_id,
            relation_type=relation_type).first()
    return duplicate


def validate_new_relation(project, case, other, relation_type) -> None:
    """Validate REL-02/03 without mutating the session."""
    if case is None or other is None:
        raise RelationError("Choose both test cases.")
    if case.id == other.id:
        raise RelationError("A test case cannot be related to itself.")
    if case.project_id != project.id or other.project_id != project.id:
        raise RelationError("Relations can only link cases in the same project.")
    if find_duplicate_relation(project.id, case.id, other.id, relation_type):
        raise RelationError("This relation already exists.")
    if relation_type not in CYCLICAL_RELATION_TYPES:
        return
    edge = dependency_edge(relation_type, case.id, other.id)
    dependent, prerequisite = edge
    path = _dependency_path(project.id, prerequisite, dependent)
    if path is not None:
        cycle = path + [prerequisite]
        chain = " → ".join(_identifiers_for(cycle))
        raise RelationError(
            f"This dependency would create a cycle: {chain}", chain=cycle)


def create_relation(project, case, other, relation_type, actor):
    validate_new_relation(project, case, other, relation_type)
    row = TMTestCaseRelation(
        project_id=project.id, case_id=case.id, related_case_id=other.id,
        relation_type=relation_type, created_by=actor)
    db.session.add(row)
    return row


def relation_rows_for_case(case):
    """Both-direction display rows for REL-04/REL-08."""
    rows = []
    outgoing = TMTestCaseRelation.query.filter_by(case_id=case.id).all()
    incoming = TMTestCaseRelation.query.filter_by(related_case_id=case.id).all()
    for rel in outgoing:
        rows.append({"relation": rel, "other": rel.related_case,
                     "label": rel.relation_type.forward_label,
                     "direction": "outgoing"})
    for rel in incoming:
        rows.append({"relation": rel, "other": rel.case,
                     "label": rel.relation_type.inverse_label,
                     "direction": "incoming"})
    rows.sort(key=lambda row: (
        row["label"], row["other"].identifier if row["other"] else ""))
    return rows


def outgoing_dependencies(case_id):
    """Direct depends-on rows whose source case requires the target case."""
    return TMTestCaseRelation.query.filter_by(
        case_id=case_id, relation_type=TMCaseRelationType.DEPENDS_ON).all()


def dependency_execution_rows(plan, case, build_id, platform_id):
    """REL-05 display rows for direct dependencies in one build/platform."""
    rows = []
    for relation in outgoing_dependencies(case.id):
        other = relation.related_case
        current = current_result_in_build(
            plan.id, other.id, build_id, platform_id) if other else None
        rows.append({
            "relation": relation, "case": other, "execution": current,
            "result": current.status.value if current else "not run",
            "passed": bool(current and current.status == TMResultStatus.PASSED),
        })
    return rows


def unpassed_dependencies(plan, case, build_id, platform_id):
    return [row for row in dependency_execution_rows(
        plan, case, build_id, platform_id) if not row["passed"]]


def dependency_blocker_text(rows) -> str:
    parts = []
    for row in rows:
        case = row["case"]
        label = case.identifier if case else "missing case"
        parts.append(f"{label} is {row['result']}")
    return "; ".join(parts)


def delete_relations_for_case(case) -> int:
    """Remove both endpoint directions for REL-10; return removed count."""
    query = TMTestCaseRelation.query.filter(
        (TMTestCaseRelation.case_id == case.id) |
        (TMTestCaseRelation.related_case_id == case.id))
    rows = query.all()
    if rows:
        from .watch_svc import publish_bulk_case_relation_removal
        publish_bulk_case_relation_removal(rows)
    count = query.delete(synchronize_session=False)
    return int(count or 0)
