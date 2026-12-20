"""Delta-3 time-drift monitoring evidence

Revision ID: c03d4e5f6a71
Revises: b92d4e6f8a10
Create Date: 2026-12-20

Additive operational table recording server-clock comparisons against the
administrator-configured time source. Existing data is untouched.
"""
from alembic import op
import sqlalchemy as sa

revision = "c03d4e5f6a71"
down_revision = "b92d4e6f8a10"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "time_drift_checks",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("source", sa.String(length=255), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("server_time_utc", sa.DateTime(timezone=True), nullable=True),
        sa.Column("source_time_utc", sa.DateTime(timezone=True), nullable=True),
        sa.Column("drift_seconds", sa.Float(), nullable=True),
        sa.Column("round_trip_seconds", sa.Float(), nullable=True),
        sa.Column("threshold_seconds", sa.Float(), nullable=False,
                  server_default="5"),
        sa.Column("error", sa.Text(), nullable=False, server_default=""),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_time_drift_checks_checked_at", "time_drift_checks",
                    ["checked_at"])
    op.create_index("ix_time_drift_checks_status", "time_drift_checks",
                    ["status"])


def downgrade():
    op.drop_index("ix_time_drift_checks_status", table_name="time_drift_checks")
    op.drop_index("ix_time_drift_checks_checked_at", table_name="time_drift_checks")
    op.drop_table("time_drift_checks")
