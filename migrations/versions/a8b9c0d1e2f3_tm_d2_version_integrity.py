"""TM delta2 VER core: version integrity foundations

Revision ID: a8b9c0d1e2f3
Revises: u4v5w6x7y8z9
Create Date: 2026-12-16

Additive only: version high-water marks plus per-version execution type
and importance. Existing versions are backfilled from their case's current
classification. Author/timestamp/change-note fields already existed in the
2.9.0 schema; legacy empty change notes remain valid. Existing data behaves
as before until a locked version edit or version deletion is attempted.
"""
from alembic import op
import sqlalchemy as sa

revision = "a8b9c0d1e2f3"
down_revision = "u4v5w6x7y8z9"
branch_labels = None
depends_on = None


def _columns(table):
    from sqlalchemy import inspect as _inspect
    return {row["name"] for row in _inspect(op.get_bind()).get_columns(table)}


def _backfill_case_versions(bind):
    rows = bind.execute(sa.text(
        "SELECT id, execution_type, importance FROM tm_test_cases")).mappings()
    for row in rows:
        bind.execute(
            sa.text("UPDATE tm_test_case_versions SET "
                    "execution_type = :execution_type, importance = :importance "
                    "WHERE case_id = :case_id"),
            {"execution_type": row["execution_type"],
             "importance": row["importance"], "case_id": row["id"]})


def _backfill_sequence(bind, table, versions_table, owner_column):
    rows = bind.execute(sa.text(
        f"SELECT id, current_version FROM {table}")).mappings()
    for row in rows:
        highest = bind.execute(
            sa.text(f"SELECT MAX(version) FROM {versions_table} "
                    f"WHERE {owner_column} = :owner_id"),
            {"owner_id": row["id"]}).scalar() or 0
        value = max(highest, row["current_version"] or 1, 1)
        bind.execute(
            sa.text(f"UPDATE {table} SET version_seq = :value WHERE id = :id"),
            {"value": value, "id": row["id"]})


def upgrade() -> None:
    case_columns = _columns("tm_test_cases")
    if "version_seq" not in case_columns:
        with op.batch_alter_table("tm_test_cases") as batch:
            batch.add_column(sa.Column("version_seq", sa.Integer(),
                                       nullable=False, server_default="1"))
    version_columns = _columns("tm_test_case_versions")
    with op.batch_alter_table("tm_test_case_versions") as batch:
        if "execution_type" not in version_columns:
            batch.add_column(sa.Column(
                "execution_type",
                sa.Enum("manual", "automated", "both", name="tmexecutiontype",
                        create_type=False),
                nullable=False, server_default="manual"))
        if "importance" not in version_columns:
            batch.add_column(sa.Column(
                "importance",
                sa.Enum("high", "medium", "low", name="tmimportance",
                        create_type=False),
                nullable=False, server_default="medium"))
    requirement_columns = _columns("tm_requirements")
    if "version_seq" not in requirement_columns:
        with op.batch_alter_table("tm_requirements") as batch:
            batch.add_column(sa.Column("version_seq", sa.Integer(),
                                       nullable=False, server_default="1"))
    bind = op.get_bind()
    _backfill_case_versions(bind)
    _backfill_sequence(bind, "tm_test_cases", "tm_test_case_versions", "case_id")
    _backfill_sequence(bind, "tm_requirements", "tm_requirement_versions",
                       "requirement_id")


def downgrade() -> None:
    with op.batch_alter_table("tm_requirements") as batch:
        batch.drop_column("version_seq")
    with op.batch_alter_table("tm_test_case_versions") as batch:
        batch.drop_column("importance")
        batch.drop_column("execution_type")
    with op.batch_alter_table("tm_test_cases") as batch:
        batch.drop_column("version_seq")
