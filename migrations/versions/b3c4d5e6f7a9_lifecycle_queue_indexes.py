"""Lifecycle queue indexes

Revision ID: b3c4d5e6f7a9
Revises: f16a7b8c9d05
Create Date: 2026-12-22

Additive indexes for the hot worker lifecycle scans over the durable outbox
and background log-export queues.
"""

from alembic import op

revision = "b3c4d5e6f7a9"
down_revision = "f16a7b8c9d05"
branch_labels = None
depends_on = None

INDEXES = (
    ("ix_outbox_events_status_available", "outbox_events",
     ["status", "available_at"]),
    ("ix_log_export_jobs_status_expires", "log_export_jobs",
     ["status", "expires_at"]),
)


def upgrade() -> None:
    for name, table, columns in INDEXES:
        op.create_index(name, table, columns)


def downgrade() -> None:
    for name, table, _columns in reversed(INDEXES):
        op.drop_index(name, table_name=table)
