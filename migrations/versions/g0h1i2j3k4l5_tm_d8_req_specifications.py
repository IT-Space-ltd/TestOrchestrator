"""TM delta1 D8: requirement specifications, relations, revisioned coverage

Revision ID: g0h1i2j3k4l5
Revises: f7a8b9c0d2e3
Create Date: 2026-12-15

Additive only. Existing projects receive one default requirement
specification and all existing groups/requirements are attached to it;
existing coverage links are pinned to the requirement revision current
at migration time.
"""
from datetime import datetime, timezone
import uuid

from alembic import op
import sqlalchemy as sa

revision = "g0h1i2j3k4l5"
down_revision = "f7a8b9c0d2e3"
branch_labels = None
depends_on = None


def _spec_table():
    return sa.table(
        "tm_requirement_specifications",
        sa.column("id", sa.String(32)),
        sa.column("project_id", sa.String(32)),
        sa.column("title", sa.String(255)),
        sa.column("scope", sa.Text),
        sa.column("type", sa.Enum(
            "functional", "non_functional", "constraint", "interface",
            "other", name="tmrequirementspecificationtype")),
        sa.column("status", sa.Enum(
            "draft", "valid", "implemented", "obsolete",
            name="tmrequirementspecificationstatus")),
        sa.column("order", sa.Integer),
        sa.column("created_by", sa.String(64)),
        sa.column("created_at", sa.DateTime(timezone=True)),
    )


def upgrade() -> None:
    op.create_table(
        "tm_requirement_specifications",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("project_id", sa.String(32), sa.ForeignKey("tm_projects.id"),
                  nullable=False),
        sa.Column("title", sa.String(255), nullable=False),
        sa.Column("scope", sa.Text, nullable=False, server_default=""),
        sa.Column("type",
                  sa.Enum("functional", "non_functional", "constraint",
                          "interface", "other",
                          name="tmrequirementspecificationtype"),
                  nullable=False, server_default="functional"),
        sa.Column("status",
                  sa.Enum("draft", "valid", "implemented", "obsolete",
                          name="tmrequirementspecificationstatus"),
                  nullable=False, server_default="draft"),
        sa.Column("order", sa.Integer, nullable=False, server_default="0"),
        sa.Column("created_by", sa.String(64), nullable=False,
                  server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_tm_requirement_specifications_project_id",
                    "tm_requirement_specifications", ["project_id"])

    op.create_table(
        "tm_requirement_relations",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("project_id", sa.String(32), sa.ForeignKey("tm_projects.id"),
                  nullable=False),
        sa.Column("requirement_id", sa.String(32),
                  sa.ForeignKey("tm_requirements.id"), nullable=False),
        sa.Column("related_requirement_id", sa.String(32),
                  sa.ForeignKey("tm_requirements.id"), nullable=False),
        sa.Column("relation_type",
                  sa.Enum("parent_child", "depends_on", "blocks", "related",
                          "duplicate", name="tmrequirementrelationtype"),
                  nullable=False),
        sa.Column("created_by", sa.String(64), nullable=False,
                  server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("requirement_id", "related_requirement_id",
                            "relation_type",
                            name="uq_tm_req_relation_typed_pair"),
        sa.CheckConstraint("requirement_id <> related_requirement_id",
                           name="ck_tm_req_relation_not_self"),
    )
    op.create_index("ix_tm_requirement_relations_project_id",
                    "tm_requirement_relations", ["project_id"])
    op.create_index("ix_tm_requirement_relations_requirement_id",
                    "tm_requirement_relations", ["requirement_id"])
    op.create_index("ix_tm_requirement_relations_related_requirement_id",
                    "tm_requirement_relations", ["related_requirement_id"])

    with op.batch_alter_table("tm_requirement_groups") as batch:
        batch.add_column(sa.Column("specification_id", sa.String(32),
                                   nullable=True))
        batch.create_foreign_key(
            "fk_tm_req_groups_specification",
            "tm_requirement_specifications", ["specification_id"], ["id"])
        batch.create_index("ix_tm_requirement_groups_specification_id",
                           ["specification_id"])

    with op.batch_alter_table("tm_requirements") as batch:
        batch.add_column(sa.Column("specification_id", sa.String(32),
                                   nullable=True))
        batch.create_foreign_key(
            "fk_tm_requirements_specification",
            "tm_requirement_specifications", ["specification_id"], ["id"])
        batch.create_index("ix_tm_requirements_specification_id",
                           ["specification_id"])

    with op.batch_alter_table("tm_req_case_links") as batch:
        batch.add_column(sa.Column("requirement_version", sa.Integer,
                                   nullable=False, server_default="1"))

    conn = op.get_bind()
    specs = _spec_table()
    now = datetime.now(timezone.utc)
    projects = conn.exec_driver_sql("SELECT id FROM tm_projects").fetchall()
    for (project_id,) in projects:
        spec_id = uuid.uuid4().hex
        conn.execute(specs.insert().values(
            id=spec_id, project_id=project_id, title="Requirements",
            scope="Default requirement specification created during the "
                  "requirement-specification restructuring.",
            type="functional", status="valid", order=0,
            created_by="migration", created_at=now))
        conn.execute(sa.text(
            "UPDATE tm_requirement_groups SET specification_id = :spec_id "
            "WHERE project_id = :project_id AND specification_id IS NULL"),
            {"spec_id": spec_id, "project_id": project_id})
        conn.execute(sa.text(
            "UPDATE tm_requirements SET specification_id = :spec_id "
            "WHERE project_id = :project_id AND specification_id IS NULL"),
            {"spec_id": spec_id, "project_id": project_id})

    conn.exec_driver_sql(
        "UPDATE tm_req_case_links SET requirement_version = ("
        "SELECT current_version FROM tm_requirements "
        "WHERE tm_requirements.id = tm_req_case_links.requirement_id)")


def downgrade() -> None:
    with op.batch_alter_table("tm_req_case_links") as batch:
        batch.drop_column("requirement_version")
    with op.batch_alter_table("tm_requirements") as batch:
        batch.drop_index("ix_tm_requirements_specification_id")
        batch.drop_constraint("fk_tm_requirements_specification",
                              type_="foreignkey")
        batch.drop_column("specification_id")
    with op.batch_alter_table("tm_requirement_groups") as batch:
        batch.drop_index("ix_tm_requirement_groups_specification_id")
        batch.drop_constraint("fk_tm_req_groups_specification",
                              type_="foreignkey")
        batch.drop_column("specification_id")
    op.drop_table("tm_requirement_relations")
    op.drop_table("tm_requirement_specifications")
