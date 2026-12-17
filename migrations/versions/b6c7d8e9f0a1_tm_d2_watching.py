"""TM delta2 MON: in-app object watching

Revision ID: b6c7d8e9f0a1
Revises: a5b6c7d8e9f0
Create Date: 2026-12-17

Additive only: creates per-user watch/feed tables and adds the off-by-default
automatic-watching preference to users. Existing installations therefore have
no watches, no feed rows and unchanged behaviour until users opt in or watch
objects deliberately.
"""
from alembic import op
import sqlalchemy as sa

revision = "b6c7d8e9f0a1"
down_revision = "a5b6c7d8e9f0"
branch_labels = None
depends_on = None


def upgrade() -> None:
    from sqlalchemy import inspect as _inspect
    inspector = _inspect(op.get_bind())
    existing = set(inspector.get_table_names())

    if "tm_watches" not in existing:
        op.create_table(
            "tm_watches",
            sa.Column("id", sa.String(32), primary_key=True),
            sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"),
                      nullable=False),
            sa.Column("object_type", sa.String(32), nullable=False),
            sa.Column("object_id", sa.String(32), nullable=False),
            sa.Column("project_id", sa.String(32), nullable=False),
            sa.Column("active", sa.Boolean(), nullable=False,
                      server_default=sa.true()),
            sa.Column("automatic", sa.Boolean(), nullable=False,
                      server_default=sa.false()),
            sa.Column("created_at", sa.DateTime(timezone=True),
                      nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True),
                      nullable=False),
            sa.UniqueConstraint("user_id", "object_type", "object_id",
                                name="uq_tm_watch_user_object"),
        )
        op.create_index("ix_tm_watches_user_id", "tm_watches", ["user_id"])
        op.create_index("ix_tm_watches_object_type", "tm_watches",
                        ["object_type"])
        op.create_index("ix_tm_watches_object_id", "tm_watches",
                        ["object_id"])
        op.create_index("ix_tm_watches_project_id", "tm_watches",
                        ["project_id"])

    if "tm_watch_feed_entries" not in existing:
        op.create_table(
            "tm_watch_feed_entries",
            sa.Column("id", sa.String(32), primary_key=True),
            sa.Column("watch_id", sa.String(32),
                      sa.ForeignKey("tm_watches.id"), nullable=False),
            sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"),
                      nullable=False),
            sa.Column("project_id", sa.String(32), nullable=False),
            sa.Column("object_type", sa.String(32), nullable=False),
            sa.Column("object_id", sa.String(32), nullable=False),
            sa.Column("object_identifier", sa.String(128), nullable=False,
                      server_default=""),
            sa.Column("object_title", sa.String(255), nullable=False,
                      server_default=""),
            sa.Column("event_type", sa.String(32), nullable=False),
            sa.Column("summary", sa.String(512), nullable=False,
                      server_default=""),
            sa.Column("actor", sa.String(64), nullable=False,
                      server_default="system"),
            sa.Column("created_at", sa.DateTime(timezone=True),
                      nullable=False),
            sa.Column("read_at", sa.DateTime(timezone=True), nullable=True),
        )
        op.create_index("ix_tm_watch_feed_entries_watch_id",
                        "tm_watch_feed_entries", ["watch_id"])
        op.create_index("ix_tm_watch_feed_entries_user_id",
                        "tm_watch_feed_entries", ["user_id"])
        op.create_index("ix_tm_watch_feed_entries_project_id",
                        "tm_watch_feed_entries", ["project_id"])
        op.create_index("ix_tm_watch_feed_entries_object_type",
                        "tm_watch_feed_entries", ["object_type"])
        op.create_index("ix_tm_watch_feed_entries_object_id",
                        "tm_watch_feed_entries", ["object_id"])
        op.create_index("ix_tm_watch_feed_entries_event_type",
                        "tm_watch_feed_entries", ["event_type"])
        op.create_index("ix_tm_watch_feed_entries_created_at",
                        "tm_watch_feed_entries", ["created_at"])

    user_columns = {row["name"] for row in inspector.get_columns("users")}
    if "tm_auto_watch" not in user_columns:
        with op.batch_alter_table("users") as batch:
            batch.add_column(sa.Column(
                "tm_auto_watch", sa.Boolean(), nullable=False,
                server_default=sa.false()))


def downgrade() -> None:
    with op.batch_alter_table("users") as batch:
        batch.drop_column("tm_auto_watch")
    op.drop_index("ix_tm_watch_feed_entries_created_at",
                  table_name="tm_watch_feed_entries")
    op.drop_index("ix_tm_watch_feed_entries_event_type",
                  table_name="tm_watch_feed_entries")
    op.drop_index("ix_tm_watch_feed_entries_object_id",
                  table_name="tm_watch_feed_entries")
    op.drop_index("ix_tm_watch_feed_entries_object_type",
                  table_name="tm_watch_feed_entries")
    op.drop_index("ix_tm_watch_feed_entries_project_id",
                  table_name="tm_watch_feed_entries")
    op.drop_index("ix_tm_watch_feed_entries_user_id",
                  table_name="tm_watch_feed_entries")
    op.drop_index("ix_tm_watch_feed_entries_watch_id",
                  table_name="tm_watch_feed_entries")
    op.drop_table("tm_watch_feed_entries")
    op.drop_index("ix_tm_watches_project_id", table_name="tm_watches")
    op.drop_index("ix_tm_watches_object_id", table_name="tm_watches")
    op.drop_index("ix_tm_watches_object_type", table_name="tm_watches")
    op.drop_index("ix_tm_watches_user_id", table_name="tm_watches")
    op.drop_table("tm_watches")
