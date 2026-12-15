"""TM copy phase 2 requirement structure metadata

Revision ID: d8e9f0a1b2c3
Revises: c7d8e9f0a1b2
Create Date: 2026-12-15

Additive only: requirement groups gain the same nullable origin-reference
attribute set as other copied objects, requirements gain an ordered-tree
position with a server default for existing rows, and the missing
keyword-to-requirement association table is added so requirement keywords
can participate in copy dependency matching.
"""
from alembic import op
import sqlalchemy as sa

revision = "d8e9f0a1b2c3"
down_revision = "c7d8e9f0a1b2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "tm_requirement_keywords",
        sa.Column("keyword_id", sa.String(32), nullable=False),
        sa.Column("requirement_id", sa.String(32), nullable=False),
        sa.ForeignKeyConstraint(["keyword_id"], ["tm_keywords.id"]),
        sa.ForeignKeyConstraint(["requirement_id"], ["tm_requirements.id"]),
        sa.PrimaryKeyConstraint("keyword_id", "requirement_id"),
    )
    op.create_index("ix_tm_requirement_keywords_requirement_id",
                    "tm_requirement_keywords", ["requirement_id"])

    with op.batch_alter_table("tm_requirement_groups") as batch:
        batch.add_column(sa.Column("origin_project_code", sa.String(16),
                                   nullable=True))
        batch.add_column(sa.Column("origin_identifier", sa.String(64),
                                   nullable=True))
        batch.add_column(sa.Column("origin_version", sa.Integer(),
                                   nullable=True))
        batch.add_column(sa.Column("origin_copied_at",
                                   sa.DateTime(timezone=True), nullable=True))
        batch.add_column(sa.Column("origin_copied_by", sa.String(64),
                                   nullable=True))
        batch.add_column(sa.Column("origin_copy_run_id", sa.String(32),
                                   nullable=True))
        batch.create_foreign_key(
            "fk_tm_requirement_groups_origin_copy_run", "tm_copy_runs",
            ["origin_copy_run_id"], ["id"])
        batch.create_index("ix_tm_requirement_groups_origin_copy_run_id",
                           ["origin_copy_run_id"])
        batch.create_index("ix_tm_requirement_groups_origin_lookup",
                           ["origin_project_code", "origin_identifier"])

    with op.batch_alter_table("tm_requirements") as batch:
        batch.add_column(sa.Column("order", sa.Integer(), nullable=False,
                                   server_default="0"))


def downgrade() -> None:
    op.drop_index("ix_tm_requirement_keywords_requirement_id",
                  table_name="tm_requirement_keywords")
    op.drop_table("tm_requirement_keywords")
    with op.batch_alter_table("tm_requirements") as batch:
        batch.drop_column("order")
    with op.batch_alter_table("tm_requirement_groups") as batch:
        batch.drop_index("ix_tm_requirement_groups_origin_lookup")
        batch.drop_index("ix_tm_requirement_groups_origin_copy_run_id")
        batch.drop_constraint("fk_tm_requirement_groups_origin_copy_run",
                              type_="foreignkey")
        for column in ("origin_copy_run_id", "origin_copied_by",
                       "origin_copied_at", "origin_version",
                       "origin_identifier", "origin_project_code"):
            batch.drop_column(column)
