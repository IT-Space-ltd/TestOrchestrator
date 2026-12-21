"""Audit review coverage, exceptions, record history indexes and export formats

Revision ID: c04d5e6f7a82
Revises: b03c4d5e6f71
Create Date: 2026-12-22

Additive only: review/coverage/exception tables, one off-by-default project
option, additional audit-search indexes and the export-format column. Existing
rows are not rewritten.
"""
from alembic import op
import sqlalchemy as sa

revision = "c04d5e6f7a82"
down_revision = "b03c4d5e6f71"
branch_labels = None
depends_on = None


def _create_audit_reviews():
    op.create_table(
        "audit_reviews",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False,
                  server_default="open"),
        sa.Column("scope_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("scope_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("project_id", sa.String(length=64), nullable=False,
                  server_default=""),
        sa.Column("plan_id", sa.String(length=64), nullable=False,
                  server_default=""),
        sa.Column("build_id", sa.String(length=64), nullable=False,
                  server_default=""),
        sa.Column("event_category", sa.String(length=64), nullable=False,
                  server_default=""),
        sa.Column("critical_only", sa.Boolean(), nullable=False,
                  server_default=sa.false()),
        sa.Column("critical_filters", sa.Text(), nullable=False,
                  server_default="[]"),
        sa.Column("result", sa.String(length=40), nullable=False,
                  server_default=""),
        sa.Column("comment", sa.Text(), nullable=False, server_default=""),
        sa.Column("procedure_reference", sa.String(length=255), nullable=False,
                  server_default=""),
        sa.Column("entry_count", sa.Integer(), nullable=False,
                  server_default="0"),
        sa.Column("signed_entry_count", sa.Integer(), nullable=False,
                  server_default="0"),
        sa.Column("own_entry_count", sa.Integer(), nullable=False,
                  server_default="0"),
        sa.Column("created_by_user_id", sa.Integer(), nullable=False),
        sa.Column("created_by", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_by_user_id", sa.Integer(), nullable=True),
        sa.Column("completed_by", sa.String(length=64), nullable=False,
                  server_default=""),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("signature_id", sa.String(length=32), nullable=True),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["completed_by_user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["signature_id"], ["electronic_signatures.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    for name, columns in (
        ("ix_audit_reviews_status", ["status"]),
        ("ix_audit_reviews_scope_start", ["scope_start"]),
        ("ix_audit_reviews_scope_end", ["scope_end"]),
        ("ix_audit_reviews_project_id", ["project_id"]),
        ("ix_audit_reviews_plan_id", ["plan_id"]),
        ("ix_audit_reviews_build_id", ["build_id"]),
        ("ix_audit_reviews_created_by_user_id", ["created_by_user_id"]),
        ("ix_audit_reviews_completed_by_user_id", ["completed_by_user_id"]),
        ("ix_audit_reviews_signature_id", ["signature_id"]),
    ):
        op.create_index(name, "audit_reviews", columns)


def _create_review_entries():
    op.create_table(
        "audit_review_entries",
        sa.Column("audit_event_id", sa.Integer(), nullable=False),
        sa.Column("review_id", sa.String(length=32), nullable=False),
        sa.Column("covered_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["audit_event_id"], ["audit_events.id"]),
        sa.ForeignKeyConstraint(["review_id"], ["audit_reviews.id"]),
        sa.PrimaryKeyConstraint("audit_event_id"),
    )
    op.create_index("ix_audit_review_entries_review_id",
                    "audit_review_entries", ["review_id"])


def _create_audit_exceptions():
    op.create_table(
        "audit_exceptions",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("audit_event_id", sa.Integer(), nullable=False),
        sa.Column("review_id", sa.String(length=32), nullable=False),
        sa.Column("comment", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False,
                  server_default="open"),
        sa.Column("owner_user_id", sa.Integer(), nullable=True),
        sa.Column("owner_username", sa.String(length=64), nullable=False,
                  server_default=""),
        sa.Column("flagged_by_user_id", sa.Integer(), nullable=False),
        sa.Column("flagged_by", sa.String(length=64), nullable=False),
        sa.Column("flagged_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("resolution_comment", sa.Text(), nullable=False,
                  server_default=""),
        sa.Column("resolved_by_user_id", sa.Integer(), nullable=True),
        sa.Column("resolved_by", sa.String(length=64), nullable=False,
                  server_default=""),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("resolution_signature_id", sa.String(length=32),
                  nullable=True),
        sa.ForeignKeyConstraint(["audit_event_id"], ["audit_events.id"]),
        sa.ForeignKeyConstraint(["review_id"], ["audit_reviews.id"]),
        sa.ForeignKeyConstraint(["owner_user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["flagged_by_user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["resolved_by_user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["resolution_signature_id"],
                                ["electronic_signatures.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    for name, columns in (
        ("ix_audit_exceptions_audit_event_id", ["audit_event_id"]),
        ("ix_audit_exceptions_review_id", ["review_id"]),
        ("ix_audit_exceptions_status", ["status"]),
        ("ix_audit_exceptions_owner_user_id", ["owner_user_id"]),
        ("ix_audit_exceptions_flagged_by_user_id", ["flagged_by_user_id"]),
        ("ix_audit_exceptions_resolved_by_user_id", ["resolved_by_user_id"]),
        ("ix_audit_exceptions_resolution_signature_id",
         ["resolution_signature_id"]),
        ("ix_audit_exceptions_review_event", ["review_id", "audit_event_id"]),
    ):
        op.create_index(name, "audit_exceptions", columns)


def _sqlite_barriers():
    statements = (
        "CREATE TRIGGER audit_reviews_no_delete BEFORE DELETE ON audit_reviews "
        "FOR EACH ROW BEGIN SELECT RAISE(ABORT, 'audit records are immutable'); END",
        "CREATE TRIGGER audit_reviews_completed_no_update BEFORE UPDATE ON audit_reviews "
        "FOR EACH ROW WHEN OLD.status = 'completed' BEGIN "
        "SELECT RAISE(ABORT, 'completed audit reviews are immutable'); END",
        "CREATE TRIGGER audit_review_entries_no_update BEFORE UPDATE ON audit_review_entries "
        "FOR EACH ROW BEGIN SELECT RAISE(ABORT, 'audit records are immutable'); END",
        "CREATE TRIGGER audit_review_entries_no_delete BEFORE DELETE ON audit_review_entries "
        "FOR EACH ROW BEGIN SELECT RAISE(ABORT, 'audit records are immutable'); END",
        "CREATE TRIGGER audit_exceptions_no_delete BEFORE DELETE ON audit_exceptions "
        "FOR EACH ROW BEGIN SELECT RAISE(ABORT, 'audit records are immutable'); END",
        "CREATE TRIGGER audit_exceptions_resolved_no_update BEFORE UPDATE ON audit_exceptions "
        "FOR EACH ROW WHEN OLD.status = 'resolved' BEGIN "
        "SELECT RAISE(ABORT, 'resolved audit exceptions are immutable'); END",
    )
    for statement in statements:
        op.execute(statement)


def _postgres_barriers():
    op.execute(
        "CREATE OR REPLACE FUNCTION audit_reject_completed_review_update() "
        "RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN "
        "IF OLD.status = 'completed' THEN "
        "RAISE EXCEPTION 'completed audit reviews are immutable'; END IF; "
        "RETURN NEW; END; $$")
    op.execute(
        "CREATE OR REPLACE FUNCTION audit_reject_resolved_exception_update() "
        "RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN "
        "IF OLD.status = 'resolved' THEN "
        "RAISE EXCEPTION 'resolved audit exceptions are immutable'; END IF; "
        "RETURN NEW; END; $$")
    op.execute(
        "CREATE TRIGGER audit_reviews_no_delete BEFORE DELETE ON audit_reviews "
        "FOR EACH ROW EXECUTE FUNCTION audit_reject_mutation()")
    op.execute(
        "CREATE TRIGGER audit_reviews_completed_no_update BEFORE UPDATE ON audit_reviews "
        "FOR EACH ROW EXECUTE FUNCTION audit_reject_completed_review_update()")
    for table in ("audit_review_entries",):
        op.execute(
            f"CREATE TRIGGER {table}_barrier BEFORE UPDATE OR DELETE ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION audit_reject_mutation()")
    op.execute(
        "CREATE TRIGGER audit_exceptions_no_delete BEFORE DELETE ON audit_exceptions "
        "FOR EACH ROW EXECUTE FUNCTION audit_reject_mutation()")
    op.execute(
        "CREATE TRIGGER audit_exceptions_resolved_no_update BEFORE UPDATE ON audit_exceptions "
        "FOR EACH ROW EXECUTE FUNCTION audit_reject_resolved_exception_update()")


def upgrade():
    _create_audit_reviews()
    _create_review_entries()
    _create_audit_exceptions()
    with op.batch_alter_table("tm_projects") as batch:
        batch.add_column(sa.Column(
            "opt_require_audit_review_before_build_close", sa.Boolean(),
            nullable=False, server_default=sa.false()))
    with op.batch_alter_table("log_export_jobs") as batch:
        batch.add_column(sa.Column(
            "format", sa.String(length=8), nullable=False,
            server_default="csv"))
    # GX-REV-10 access paths. Single-column indexes already existed for some
    # fields; composites make exact filtered + date ordered scans index-only
    # in the common review/search combinations rather than scanning the chain.
    for name, columns in (
        ("ix_audit_events_occurred_at", ["occurred_at"]),
        ("ix_audit_events_actor_key", ["actor_key"]),
        ("ix_audit_events_object_type_id", ["object_type", "object_id"]),
        ("ix_audit_events_event_code_occurred", ["event_code", "occurred_at"]),
        ("ix_audit_events_project_occurred", ["project_id", "occurred_at"]),
        ("ix_audit_events_source_outcome_date",
         ["source", "outcome", "occurred_at"]),
        ("ix_audit_events_event", ["event"]),
    ):
        op.create_index(name, "audit_events", columns)
    dialect = op.get_bind().dialect.name
    if dialect == "sqlite":
        _sqlite_barriers()
    elif dialect.startswith("postgres"):
        _postgres_barriers()


def downgrade():
    # The implementation phase is additive; downgrade is provided only for
    # alembic completeness and is not used by product upgrades.
    dialect = op.get_bind().dialect.name
    if dialect == "sqlite":
        for trigger in (
            "audit_exceptions_resolved_no_update", "audit_exceptions_no_delete",
            "audit_review_entries_no_delete", "audit_review_entries_no_update",
            "audit_reviews_completed_no_update", "audit_reviews_no_delete",
        ):
            op.execute(f"DROP TRIGGER IF EXISTS {trigger}")
    elif dialect.startswith("postgres"):
        for trigger, table in (
            ("audit_exceptions_resolved_no_update", "audit_exceptions"),
            ("audit_exceptions_no_delete", "audit_exceptions"),
            ("audit_review_entries_barrier", "audit_review_entries"),
            ("audit_reviews_completed_no_update", "audit_reviews"),
            ("audit_reviews_no_delete", "audit_reviews"),
        ):
            op.execute(f"DROP TRIGGER IF EXISTS {trigger} ON {table}")
    for name in (
        "ix_audit_events_source_outcome_date",
        "ix_audit_events_project_occurred",
        "ix_audit_events_event_code_occurred",
        "ix_audit_events_object_type_id", "ix_audit_events_actor_key",
        "ix_audit_events_occurred_at", "ix_audit_events_event",
    ):
        op.drop_index(name, table_name="audit_events")
    with op.batch_alter_table("log_export_jobs") as batch:
        batch.drop_column("format")
    with op.batch_alter_table("tm_projects") as batch:
        batch.drop_column("opt_require_audit_review_before_build_close")
    op.drop_table("audit_exceptions")
    op.drop_table("audit_review_entries")
    op.drop_table("audit_reviews")
