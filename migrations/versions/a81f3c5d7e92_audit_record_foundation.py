"""Delta-3 audit record foundation

Revision ID: a81f3c5d7e92
Revises: c77b92fbb6f1
Create Date: 2026-12-20

Additive rich audit schema: structured event/actor/object/outcome/source
columns, unbounded linked changed values, actor identity snapshots,
administrator-extensible mandatory-reason policies and the row-lock sequence
counter. Existing rows are preserved byte-for-byte in their original columns
and marked as legacy pre-chain records.
"""
from alembic import op
import sqlalchemy as sa

revision = "a81f3c5d7e92"
down_revision = "c77b92fbb6f1"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "audit_sequence_state",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("next_sequence", sa.Integer(), nullable=False,
                  server_default="1"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.execute("INSERT INTO audit_sequence_state (id, next_sequence) VALUES (1, 1)")

    op.create_table(
        "audit_reason_policies",
        sa.Column("event_code", sa.String(length=96), nullable=False),
        sa.Column("created_by_user_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("event_code"),
    )

    op.create_table(
        "audit_actor_identities",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("audit_event_id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=True),
        sa.Column("actor_key", sa.String(length=64), nullable=False,
                  server_default=""),
        sa.Column("username", sa.String(length=64), nullable=False,
                  server_default=""),
        sa.Column("display_name", sa.String(length=128), nullable=False,
                  server_default=""),
        sa.Column("pseudonymised", sa.Boolean(), nullable=False,
                  server_default=sa.false()),
        sa.ForeignKeyConstraint(["audit_event_id"], ["audit_events.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("audit_event_id", name="uq_audit_identity_event"),
    )
    op.create_index("ix_audit_actor_identities_audit_event_id",
                    "audit_actor_identities", ["audit_event_id"])
    op.create_index("ix_audit_actor_identities_user_id",
                    "audit_actor_identities", ["user_id"])

    op.create_table(
        "audit_event_values",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("audit_event_id", sa.Integer(), nullable=False),
        sa.Column("field_name", sa.String(length=128), nullable=False),
        sa.Column("value_side", sa.String(length=8), nullable=False),
        sa.Column("value_hash", sa.String(length=64), nullable=False),
        sa.Column("value_text", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["audit_event_id"], ["audit_events.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_audit_event_values_audit_event_id",
                    "audit_event_values", ["audit_event_id"])

    with op.batch_alter_table("audit_events", schema=None) as batch_op:
        batch_op.add_column(sa.Column("detail_full", sa.Text(), nullable=False,
                                      server_default=""))
        batch_op.add_column(sa.Column("sequence_no", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("actor_user_id", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("actor_key", sa.String(length=64), nullable=False,
                                      server_default=""))
        batch_op.add_column(sa.Column("event_code", sa.String(length=96), nullable=False,
                                      server_default=""))
        batch_op.add_column(sa.Column("object_type", sa.String(length=64), nullable=False,
                                      server_default=""))
        batch_op.add_column(sa.Column("object_id", sa.String(length=128), nullable=False,
                                      server_default=""))
        batch_op.add_column(sa.Column("project_id", sa.String(length=64), nullable=False,
                                      server_default=""))
        batch_op.add_column(sa.Column("outcome", sa.String(length=16), nullable=False,
                                      server_default="success"))
        batch_op.add_column(sa.Column("source", sa.String(length=16), nullable=False,
                                      server_default="system"))
        batch_op.add_column(sa.Column("request_id", sa.String(length=64), nullable=False,
                                      server_default=""))
        batch_op.add_column(sa.Column("session_id", sa.String(length=64), nullable=False,
                                      server_default=""))
        batch_op.add_column(sa.Column("token_id", sa.String(length=64), nullable=False,
                                      server_default=""))
        batch_op.add_column(sa.Column("reason", sa.Text(), nullable=False,
                                      server_default=""))
        batch_op.add_column(sa.Column("changes_json", sa.Text(), nullable=False,
                                      server_default="{}"))
        batch_op.add_column(sa.Column("content_reference", sa.String(length=256),
                                      nullable=False, server_default=""))
        batch_op.add_column(sa.Column("content_hash", sa.String(length=64),
                                      nullable=False, server_default=""))
        batch_op.add_column(sa.Column("is_legacy", sa.Boolean(), nullable=False,
                                      server_default=sa.false()))
        batch_op.add_column(sa.Column("previous_hash", sa.String(length=64),
                                      nullable=False, server_default=""))
        batch_op.add_column(sa.Column("record_hash", sa.String(length=64),
                                      nullable=False, server_default=""))
        batch_op.create_foreign_key(
            "fk_audit_events_actor_user_id", "users", ["actor_user_id"], ["id"])
        batch_op.create_index("ix_audit_events_sequence_no", ["sequence_no"], unique=True)
        batch_op.create_index("ix_audit_events_actor_user_id", ["actor_user_id"])
        batch_op.create_index("ix_audit_events_event_code", ["event_code"])
        batch_op.create_index("ix_audit_events_object_id", ["object_id"])
        batch_op.create_index("ix_audit_events_project_id", ["project_id"])
        batch_op.create_index("ix_audit_events_outcome", ["outcome"])
        batch_op.create_index("ix_audit_events_source", ["source"])
        batch_op.create_index("ix_audit_events_request_id", ["request_id"])
        batch_op.create_index("ix_audit_events_is_legacy", ["is_legacy"])

    op.execute(sa.text("UPDATE audit_events SET is_legacy = :legacy")
               .bindparams(legacy=True))


def downgrade():
    with op.batch_alter_table("audit_events", schema=None) as batch_op:
        for name in ("ix_audit_events_is_legacy", "ix_audit_events_request_id",
                     "ix_audit_events_source", "ix_audit_events_outcome",
                     "ix_audit_events_project_id", "ix_audit_events_object_id",
                     "ix_audit_events_event_code", "ix_audit_events_actor_user_id",
                     "ix_audit_events_sequence_no"):
            batch_op.drop_index(name)
        batch_op.drop_constraint("fk_audit_events_actor_user_id", type_="foreignkey")
        for name in ("record_hash", "previous_hash", "is_legacy", "content_hash",
                     "content_reference", "changes_json", "reason", "token_id",
                     "session_id", "request_id", "source", "outcome", "project_id",
                     "object_id", "object_type", "event_code", "actor_key",
                     "actor_user_id", "sequence_no", "detail_full"):
            batch_op.drop_column(name)
    op.drop_index("ix_audit_event_values_audit_event_id", table_name="audit_event_values")
    op.drop_table("audit_event_values")
    op.drop_index("ix_audit_actor_identities_user_id", table_name="audit_actor_identities")
    op.drop_index("ix_audit_actor_identities_audit_event_id", table_name="audit_actor_identities")
    op.drop_table("audit_actor_identities")
    op.drop_table("audit_reason_policies")
    op.drop_table("audit_sequence_state")
