"""Shared per-version keyword predicates and mutation helpers (KWV)."""

from ..extensions import db
from .models import TMCaseVersionKeyword, TMKeyword


def _version_id(version_or_id):
    return getattr(version_or_id, "id", version_or_id)


def keyword_rows_for_versions(version_ids):
    ids = [str(value) for value in dict.fromkeys(version_ids) if value]
    if not ids:
        return []
    return TMCaseVersionKeyword.query.filter(
        TMCaseVersionKeyword.version_id.in_(ids)).all()


def keyword_map_for_versions(version_ids):
    """version_id -> sorted keyword objects for one batch of versions."""
    rows = keyword_rows_for_versions(version_ids)
    keyword_ids = {row.keyword_id for row in rows}
    keywords = {row.id: row for row in TMKeyword.query.filter(
        TMKeyword.id.in_(keyword_ids)).all()} if keyword_ids else {}
    out = {}
    for link in rows:
        keyword = keywords.get(link.keyword_id)
        if keyword is not None:
            out.setdefault(link.version_id, []).append(keyword)
    for values in out.values():
        values.sort(key=lambda row: row.name.lower())
    return out


def keywords_of_version(version_or_id):
    version_id = _version_id(version_or_id)
    return keyword_map_for_versions([version_id]).get(version_id, [])


def keyword_ids_of_version(version_or_id) -> set[str]:
    version_id = _version_id(version_or_id)
    return {row.keyword_id for row in keyword_rows_for_versions([version_id])}


def keyword_names_of_version(version_or_id) -> list[str]:
    return [keyword.name for keyword in keywords_of_version(version_or_id)]


def copy_case_version_keywords(source_version, target_version) -> None:
    """KWV-01: a copied version starts with its source version's keywords."""
    if source_version is None or target_version is None:
        return
    existing = keyword_ids_of_version(target_version)
    for row in keyword_rows_for_versions([source_version.id]):
        if row.keyword_id not in existing:
            db.session.add(TMCaseVersionKeyword(
                keyword_id=row.keyword_id, version_id=target_version.id))
            existing.add(row.keyword_id)


def replace_version_keywords(project, version, keyword_ids):
    """Replace one version's checked keyword set with project-valid rows.

    Returns ``(added, removed, remaining)`` keyword objects so callers can
    write precise audit details. Keyword assignment is VER-03 metadata: this
    helper deliberately does not inspect the version content lock.
    """
    valid = {row.id: row for row in TMKeyword.query.filter_by(
        project_id=project.id).all()}
    wanted = {keyword_id for keyword_id in keyword_ids if keyword_id in valid}
    rows = TMCaseVersionKeyword.query.filter_by(version_id=version.id).all()
    existing = {row.keyword_id for row in rows}
    removed_ids = existing - wanted
    added_ids = wanted - existing
    for row in rows:
        if row.keyword_id in removed_ids:
            db.session.delete(row)
    for keyword_id in sorted(added_ids):
        db.session.add(TMCaseVersionKeyword(
            keyword_id=keyword_id, version_id=version.id))
    added = sorted((valid[keyword_id] for keyword_id in added_ids),
                   key=lambda row: row.name.lower())
    removed = sorted((valid[keyword_id] for keyword_id in removed_ids),
                     key=lambda row: row.name.lower())
    remaining = sorted((valid[keyword_id] for keyword_id in wanted),
                       key=lambda row: row.name.lower())
    return added, removed, remaining


def version_ids_with_keyword(keyword_id, version_ids=None) -> set[str]:
    query = TMCaseVersionKeyword.query.filter_by(keyword_id=keyword_id)
    if version_ids is not None:
        ids = [str(value) for value in version_ids if value]
        if not ids:
            return set()
        query = query.filter(TMCaseVersionKeyword.version_id.in_(ids))
    return {row.version_id for row in query.all()}
