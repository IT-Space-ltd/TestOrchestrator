"""TM delta2 REL: test case relations and dependency enforcement

Revision ID: a5b6c7d8e9f0
Revises: f4a5b6c7d8e9
Create Date: 2026-12-17

Additive only: creates the case-level relation table and adds the
off-by-default project enforcement switch. Existing projects therefore keep
warning-only dependency visibility and no existing rows are rewritten.
"""
from alembic import op
import sqlalchemy as sa

revision = "a5b6c7d8e9f0"
down_revision = "f4a5b6c7d8e9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    from sqlalchemy import inspect as _inspect
    inspector = _inspect(op.get_bind())
    existing = set(inspector.get_table_names())
    if "tm_test_case_relations" not in existing:
        op.create_table(
            "tm_test_case_relations",
            sa.Column("id", sa.String(32), primary_key=True),
            sa.Column("project_id", sa.String(32),
                      sa.ForeignKey("tm_projects.id"), nullable=False),
            sa.Column("case_id", sa.String(32),
                      sa.ForeignKey("tm_test_cases.id"), nullable=False),
            sa.Column("related_case_id", sa.String(32),
                      sa.ForeignKey("tm_test_cases.id"), nullable=False),
            sa.Column("relation_type", sa.Enum(
                "related_to", "depends_on", "blocks", "duplicate_of",
                name="tmcaserelationtype"), nullable=False),
            sa.Column("created_by", sa.String(64), nullable=False,
                      server_default=""),
            sa.Column("created_at", sa.DateTime(timezone=True),
                      nullable=False),
            sa.UniqueConstraint("case_id", "related_case_id",
                                "relation_type",
                                name="uq_tm_case_relation_typed_pair"),
            sa.CheckConstraint("case_id <> related_case_id",
                               name="ck_tm_case_relation_not_self"),
        )
        op.create_index("ix_tm_test_case_relations_project_id",
                        "tm_test_case_relations", ["project_id"])
        op.create_index("ix_tm_test_case_relations_case_id",
                        "tm_test_case_relations", ["case_id"])
        op.create_index("ix_tm_test_case_relations_related_case_id",
                        "tm_test_case_relations", ["related_case_id"])

    columns = {row["name"] for row in inspector.get_columns("tm_projects")}
    if "opt_enforce_dependencies" not in columns:
        with op.batch_alter_table("tm_projects") as batch:
            batch.add_column(sa.Column(
                "opt_enforce_dependencies", sa.Boolean(),
                nullable=False, server_default=sa.false()))


def downgrade() -> None:
    with op.batch_alter_table("tm_projects") as batch:
        batch.drop_column("opt_enforce_dependencies")
    op.drop_index("ix_tm_test_case_relations_related_case_id",
                  table_name="tm_test_case_relations")
    op.drop_index("ix_tm_test_case_relations_case_id",
                  table_name="tm_test_case_relations")
    op.drop_index("ix_tm_test_case_relations_project_id",
                  table_name="tm_test_case_relations")
    op.drop_table("tm_test_case_relations")
