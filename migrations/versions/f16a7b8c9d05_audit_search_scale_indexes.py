"""Audit search scale indexes

Revision ID: f16a7b8c9d05
Revises: e05f6a7b8c94
Create Date: 2026-12-22

Additive covering indexes for deterministic high-volume audit search pages.
"""

from alembic import op
import sqlalchemy as sa

revision = "f16a7b8c9d05"
down_revision = "e05f6a7b8c94"
branch_labels = None
depends_on = None

ACTOR_EXPRESSION = "coalesce(nullif(actor_key, ''), username)"

INDEXES = (
    ("ix_audit_events_occurred_id", ["occurred_at", "id"]),
    ("ix_audit_events_actor_identity_id",
     [sa.text(ACTOR_EXPRESSION), "id"]),
    ("ix_audit_events_actor_identity_date_id",
     [sa.text(ACTOR_EXPRESSION), "occurred_at", "id"]),
    ("ix_audit_events_event_code_id_occurred",
     ["event_code", "id", "occurred_at"]),
    ("ix_audit_events_object_type_id_occurred_id",
     ["object_type", "object_id", "occurred_at", "id"]),
    ("ix_audit_events_project_source_outcome_id",
     ["project_id", "source", "outcome", "id"]),
    ("ix_audit_events_request_occurred_id",
     ["request_id", "occurred_at", "id"]),
)


def upgrade():
    for name, columns in INDEXES:
        op.create_index(name, "audit_events", columns)


def downgrade():
    for name, _columns in reversed(INDEXES):
        op.drop_index(name, table_name="audit_events")
