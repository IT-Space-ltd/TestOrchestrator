"""Retire legacy case-level keyword assignments

Revision ID: c77b92fbb6f1
Revises: e5f7a9b1c3d7
Create Date: 2026-12-19

Runtime keyword assignments have been version-scoped since the per-version
keyword migration. The legacy case-level table still accepted rows that no
product surface could read, making such assignments invisible. Before
retiring the table, copy each straggler onto the owning case's current
version exactly once; historical versions are not rewritten here because the
earlier upgrade migration already materialized genuinely pre-upgrade rows on
every then-existing version.
"""
from alembic import op
import sqlalchemy as sa

revision = "c77b92fbb6f1"
down_revision = "e5f7a9b1c3d7"
branch_labels = None
depends_on = None

LEGACY_TABLE = "tm_case_keywords"
LEGACY_INDEX = "ix_tm_case_keywords_case_id"


def _existing_tables():
    return set(sa.inspect(op.get_bind()).get_table_names())


def upgrade():
    if LEGACY_TABLE not in _existing_tables():
        return
    op.execute(sa.text(
        "INSERT INTO tm_case_version_keywords (keyword_id, version_id) "
        "SELECT legacy.keyword_id, versions.id "
        "FROM tm_case_keywords AS legacy "
        "JOIN tm_keywords AS kw "
        "ON kw.id = legacy.keyword_id "
        "JOIN tm_test_cases AS test_cases "
        "ON test_cases.id = legacy.case_id "
        "JOIN tm_test_case_versions AS versions "
        "ON versions.case_id = test_cases.id "
        "AND versions.version = test_cases.current_version "
        "WHERE NOT EXISTS ("
        "SELECT 1 FROM tm_case_version_keywords AS existing "
        "WHERE existing.keyword_id = legacy.keyword_id "
        "AND existing.version_id = versions.id)"
    ))
    indexes = sa.inspect(op.get_bind()).get_indexes(LEGACY_TABLE)
    if any(index["name"] == LEGACY_INDEX for index in indexes):
        op.drop_index(LEGACY_INDEX, table_name=LEGACY_TABLE)
    op.drop_table(LEGACY_TABLE)


def downgrade():
    if LEGACY_TABLE not in _existing_tables():
        op.create_table(
            LEGACY_TABLE,
            sa.Column("keyword_id", sa.String(32),
                      sa.ForeignKey("tm_keywords.id"), primary_key=True),
            sa.Column("case_id", sa.String(32),
                      sa.ForeignKey("tm_test_cases.id"),
                      primary_key=True),
        )
        op.create_index(LEGACY_INDEX, LEGACY_TABLE, ["case_id"])
    op.execute(sa.text(
        "INSERT INTO tm_case_keywords (keyword_id, case_id) "
        "SELECT links.keyword_id, test_cases.id "
        "FROM tm_case_version_keywords AS links "
        "JOIN tm_test_case_versions AS versions "
        "ON versions.id = links.version_id "
        "JOIN tm_test_cases AS test_cases "
        "ON test_cases.id = versions.case_id "
        "AND versions.version = test_cases.current_version "
        "WHERE NOT EXISTS ("
        "SELECT 1 FROM tm_case_keywords AS existing "
        "WHERE existing.keyword_id = links.keyword_id "
        "AND existing.case_id = test_cases.id)"
    ))
