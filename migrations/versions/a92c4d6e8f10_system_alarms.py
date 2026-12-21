"""System alarm centre state

Revision ID: a92c4d6e8f10
Revises: c81d0e1f2a3b
Create Date: 2026-12-21

Additive operator-facing alarm state table. Existing audit, operational-log,
seal and time evidence is untouched; detectors derive state from that evidence.
"""
from alembic import op
import sqlalchemy as sa

revision = "a92c4d6e8f10"
down_revision = "c81d0e1f2a3b"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "system_alarms",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("condition", sa.String(length=64), nullable=False),
        sa.Column("source_key", sa.String(length=128), nullable=False,
                  server_default=""),
        sa.Column("state", sa.String(length=16), nullable=False,
                  server_default="active"),
        sa.Column("message", sa.Text(), nullable=False, server_default=""),
        sa.Column("details", sa.Text(), nullable=False, server_default=""),
        sa.Column("first_raised_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_raised_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_detected_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("occurrence_count", sa.Integer(), nullable=False,
                  server_default="1"),
        sa.Column("acknowledged_by_user_id", sa.Integer(), nullable=True),
        sa.Column("acknowledged_by_key", sa.String(length=64), nullable=False,
                  server_default=""),
        sa.Column("acknowledged_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("acknowledgement_comment", sa.Text(), nullable=False,
                  server_default=""),
        sa.Column("acknowledgement_expires_at", sa.DateTime(timezone=True),
                  nullable=True),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["acknowledged_by_user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("condition", "source_key",
                            name="uq_system_alarms_condition_source"),
    )
    op.create_index("ix_system_alarms_condition", "system_alarms", ["condition"])
    op.create_index("ix_system_alarms_state", "system_alarms", ["state"])
    op.create_index("ix_system_alarms_acknowledged_by_user_id",
                    "system_alarms", ["acknowledged_by_user_id"])
    op.create_index("ix_system_alarms_resolved_at", "system_alarms",
                    ["resolved_at"])


def downgrade():
    op.drop_index("ix_system_alarms_resolved_at", table_name="system_alarms")
    op.drop_index("ix_system_alarms_acknowledged_by_user_id",
                  table_name="system_alarms")
    op.drop_index("ix_system_alarms_state", table_name="system_alarms")
    op.drop_index("ix_system_alarms_condition", table_name="system_alarms")
    op.drop_table("system_alarms")
