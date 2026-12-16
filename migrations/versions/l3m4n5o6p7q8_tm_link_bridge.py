"""TM link bridge project and object links

Revision ID: l3m4n5o6p7q8
Revises: a4b5c6d7e8f9
Create Date: 2026-12-16

Additive only: introduces reversible project-link, typed object-link and
link-history tables. Cross-workspace object references intentionally have
no foreign keys into Test Orchestrator tables so either module remains
independently switchable and retainable.
"""
from alembic import op
import sqlalchemy as sa

revision = "l3m4n5o6p7q8"
down_revision = "a4b5c6d7e8f9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    from sqlalchemy import inspect as _inspect
    existing = set(_inspect(op.get_bind()).get_table_names())
    if "tm_project_links" not in existing:
        op.create_table(
            "tm_project_links",
            sa.Column("id", sa.String(32), primary_key=True),
            sa.Column("tm_project_id", sa.String(32),
                      sa.ForeignKey("tm_projects.id"), nullable=False),
            sa.Column("to_project_id", sa.String(32), nullable=False),
            sa.Column("active_tm_key", sa.String(32), nullable=True,
                      unique=True),
            sa.Column("active_to_key", sa.String(32), nullable=True,
                      unique=True),
            sa.Column("state", sa.String(16), nullable=False,
                      server_default="active"),
            sa.Column("settings_json", sa.Text(), nullable=False,
                      server_default="{}"),
            sa.Column("created_by", sa.String(64), nullable=False,
                      server_default=""),
            sa.Column("created_at", sa.DateTime(timezone=True),
                      nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True),
                      nullable=False),
            sa.Column("detached_by", sa.String(64), nullable=False,
                      server_default=""),
            sa.Column("detached_at", sa.DateTime(timezone=True),
                      nullable=True),
        )
        op.create_index("ix_tm_project_links_tm_project_id",
                        "tm_project_links", ["tm_project_id"])
        op.create_index("ix_tm_project_links_to_project_id",
                        "tm_project_links", ["to_project_id"])
        op.create_index("ix_tm_project_links_state",
                        "tm_project_links", ["state"])

    if "tm_object_links" not in existing:
        op.create_table(
            "tm_object_links",
            sa.Column("id", sa.String(32), primary_key=True),
            sa.Column("project_link_id", sa.String(32),
                      sa.ForeignKey("tm_project_links.id"), nullable=False),
            sa.Column("kind", sa.String(16), nullable=False),
            sa.Column("tm_object_type", sa.String(32), nullable=False),
            sa.Column("tm_object_id", sa.String(32), nullable=False),
            sa.Column("to_object_type", sa.String(32), nullable=False),
            sa.Column("to_object_id", sa.String(32), nullable=False),
            sa.Column("state", sa.String(16), nullable=False,
                      server_default="active"),
            sa.Column("reason", sa.String(255), nullable=False,
                      server_default=""),
            sa.Column("ignored", sa.Boolean(), nullable=False,
                      server_default=sa.false()),
            sa.Column("last_verified_at", sa.DateTime(timezone=True),
                      nullable=True),
            sa.Column("created_by", sa.String(64), nullable=False,
                      server_default=""),
            sa.Column("created_at", sa.DateTime(timezone=True),
                      nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True),
                      nullable=False),
            sa.Column("detached_by", sa.String(64), nullable=False,
                      server_default=""),
            sa.Column("detached_at", sa.DateTime(timezone=True),
                      nullable=True),
        )
        op.create_index("ix_tm_object_links_project_link_id",
                        "tm_object_links", ["project_link_id"])
        op.create_index("ix_tm_object_links_kind", "tm_object_links", ["kind"])
        op.create_index("ix_tm_object_links_tm_object_id",
                        "tm_object_links", ["tm_object_id"])
        op.create_index("ix_tm_object_links_to_object_id",
                        "tm_object_links", ["to_object_id"])
        op.create_index("ix_tm_object_links_state",
                        "tm_object_links", ["state"])

    if "tm_link_events" not in existing:
        op.create_table(
            "tm_link_events",
            sa.Column("id", sa.String(32), primary_key=True),
            sa.Column("project_link_id", sa.String(32),
                      sa.ForeignKey("tm_project_links.id"), nullable=False),
            sa.Column("object_link_id", sa.String(32),
                      sa.ForeignKey("tm_object_links.id"), nullable=True),
            sa.Column("event", sa.String(32), nullable=False),
            sa.Column("actor", sa.String(64), nullable=False,
                      server_default=""),
            sa.Column("detail", sa.String(512), nullable=False,
                      server_default=""),
            sa.Column("created_at", sa.DateTime(timezone=True),
                      nullable=False),
        )
        op.create_index("ix_tm_link_events_project_link_id",
                        "tm_link_events", ["project_link_id"])
        op.create_index("ix_tm_link_events_object_link_id",
                        "tm_link_events", ["object_link_id"])
        op.create_index("ix_tm_link_events_event", "tm_link_events", ["event"])
        op.create_index("ix_tm_link_events_created_at",
                        "tm_link_events", ["created_at"])


def downgrade() -> None:
    op.drop_table("tm_link_events")
    op.drop_table("tm_object_links")
    op.drop_table("tm_project_links")
