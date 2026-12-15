"""TM copy background job metadata

Revision ID: e9f0a1b2c3d4
Revises: d8e9f0a1b2c3
Create Date: 2026-12-15

Additive only: copy runs gain nullable/defaulted payload, progress and
cancellation columns. Existing completed immediate-copy reports keep empty
payloads and zero progress values without rewriting history.
"""
from alembic import op
import sqlalchemy as sa

revision = "e9f0a1b2c3d4"
down_revision = "d8e9f0a1b2c3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("tm_copy_runs") as batch:
        batch.add_column(sa.Column("payload_json", sa.Text(), nullable=False,
                                   server_default=""))
        batch.add_column(sa.Column("progress_total", sa.Integer(),
                                   nullable=False, server_default="0"))
        batch.add_column(sa.Column("progress_done", sa.Integer(),
                                   nullable=False, server_default="0"))
        batch.add_column(sa.Column("progress_message", sa.String(255),
                                   nullable=False, server_default=""))
        batch.add_column(sa.Column("cancel_requested", sa.Boolean(),
                                   nullable=False, server_default=sa.false()))


def downgrade() -> None:
    with op.batch_alter_table("tm_copy_runs") as batch:
        batch.drop_column("cancel_requested")
        batch.drop_column("progress_message")
        batch.drop_column("progress_done")
        batch.drop_column("progress_total")
        batch.drop_column("payload_json")
