"""TM delta2 KWV: keywords on test case versions

Revision ID: f4a5b6c7d8e9
Revises: e3f4a5b6c7d8
Create Date: 2026-12-17

Additive only: introduces the per-version keyword association and copies
every legacy case-level assignment onto every existing version of that case
(KWV-03). The legacy table is intentionally retained as the upgrade source;
runtime readers move to the version association, so newest-version reports
and pinned-version plan reports produce the same rows immediately after the
migration as they did before it.
"""
from alembic import op
import sqlalchemy as sa

revision = "f4a5b6c7d8e9"
down_revision = "e3f4a5b6c7d8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    from sqlalchemy import inspect as _inspect
    existing = set(_inspect(op.get_bind()).get_table_names())
    if "tm_case_version_keywords" not in existing:
        op.create_table(
            "tm_case_version_keywords",
            sa.Column("keyword_id", sa.String(32),
                      sa.ForeignKey("tm_keywords.id"), primary_key=True),
            sa.Column("version_id", sa.String(32),
                      sa.ForeignKey("tm_test_case_versions.id"),
                      primary_key=True),
        )
        op.create_index("ix_tm_case_version_keywords_version_id",
                        "tm_case_version_keywords", ["version_id"])

    if "tm_case_keywords" in existing:
        op.execute(sa.text(
            "INSERT INTO tm_case_version_keywords (keyword_id, version_id) "
            "SELECT legacy.keyword_id, versions.id "
            "FROM tm_case_keywords AS legacy "
            "JOIN tm_test_case_versions AS versions "
            "ON versions.case_id = legacy.case_id "
            "WHERE NOT EXISTS ("
            "SELECT 1 FROM tm_case_version_keywords AS existing "
            "WHERE existing.keyword_id = legacy.keyword_id "
            "AND existing.version_id = versions.id)"
        ))


def downgrade() -> None:
    op.drop_index("ix_tm_case_version_keywords_version_id",
                  table_name="tm_case_version_keywords")
    op.drop_table("tm_case_version_keywords")
