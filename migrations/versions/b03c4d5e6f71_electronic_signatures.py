"""Electronic signature evidence and project signature options

Revision ID: b03c4d5e6f71
Revises: a92c4d6e8f10
Create Date: 2026-12-22

Additive only: one immutable signature-evidence table and per-project switches
for optional signable actions. Existing records are not rewritten and optional
signatures remain off on upgraded installations.
"""
from alembic import op
import sqlalchemy as sa

revision = "b03c4d5e6f71"
down_revision = "a92c4d6e8f10"
branch_labels = None
depends_on = None

SIGNATURE_OPTION_COLUMNS = (
    "opt_sign_case_approval",
    "opt_sign_requirement_approval",
    "opt_sign_plan_approval",
    "opt_sign_plan_completion",
    "opt_sign_build_closure",
    "opt_sign_baseline_creation",
    "opt_sign_result_recording",
    "opt_sign_result_correction",
)


def _create_signatures_table():
    op.create_table(
        "electronic_signatures",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("signer_user_id", sa.Integer(), nullable=False),
        sa.Column("signer_username", sa.String(length=64), nullable=False),
        sa.Column("signer_printed_name", sa.String(length=128), nullable=False),
        sa.Column("signed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("meaning", sa.String(length=32), nullable=False),
        sa.Column("action", sa.String(length=64), nullable=False),
        sa.Column("comment", sa.Text(), nullable=False, server_default=""),
        sa.Column("object_type", sa.String(length=64), nullable=False),
        sa.Column("object_id", sa.String(length=64), nullable=False),
        sa.Column("object_version", sa.String(length=32), nullable=False,
                  server_default=""),
        sa.Column("object_identifier", sa.String(length=128), nullable=False,
                  server_default=""),
        sa.Column("project_id", sa.String(length=32), nullable=True),
        sa.Column("content_reference", sa.String(length=256), nullable=False,
                  server_default=""),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("auth_method", sa.String(length=32), nullable=False),
        sa.Column("request_id", sa.String(length=64), nullable=False,
                  server_default=""),
        sa.ForeignKeyConstraint(["signer_user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_electronic_signatures_signer_user_id",
                    "electronic_signatures", ["signer_user_id"])
    op.create_index("ix_electronic_signatures_signed_at",
                    "electronic_signatures", ["signed_at"])
    op.create_index("ix_electronic_signatures_meaning",
                    "electronic_signatures", ["meaning"])
    op.create_index("ix_electronic_signatures_action",
                    "electronic_signatures", ["action"])
    op.create_index("ix_electronic_signatures_object_type",
                    "electronic_signatures", ["object_type"])
    op.create_index("ix_electronic_signatures_object_id",
                    "electronic_signatures", ["object_id"])
    op.create_index("ix_electronic_signatures_project_id",
                    "electronic_signatures", ["project_id"])
    op.create_index("ix_electronic_signatures_object",
                    "electronic_signatures", ["object_type", "object_id"])


def _sqlite_barriers():
    for operation in ("UPDATE", "DELETE"):
        op.execute(
            f"CREATE TRIGGER audit_electronic_signatures_no_{operation.lower()} "
            f"BEFORE {operation} ON electronic_signatures FOR EACH ROW BEGIN "
            "SELECT RAISE(ABORT, 'audit records are immutable'); END")


def _postgres_barriers():
    # audit_reject_mutation() is created by the audit-chain migration and
    # retained by the archive-retention migration. It raises for every object
    # without a verified audit-archive deletion permit, which is exactly the
    # unconditional barrier required for signature evidence.
    op.execute(
        "CREATE TRIGGER audit_electronic_signatures_barrier BEFORE UPDATE OR DELETE "
        "ON electronic_signatures FOR EACH ROW EXECUTE FUNCTION "
        "audit_reject_mutation()")
    op.execute("REVOKE UPDATE, DELETE ON electronic_signatures FROM PUBLIC")


def upgrade():
    _create_signatures_table()
    with op.batch_alter_table("tm_projects") as batch:
        for column in SIGNATURE_OPTION_COLUMNS:
            batch.add_column(sa.Column(
                column, sa.Boolean(), nullable=False,
                server_default=sa.false()))
    dialect = op.get_bind().dialect.name
    if dialect == "sqlite":
        _sqlite_barriers()
    elif dialect.startswith("postgres"):
        _postgres_barriers()


def downgrade():
    dialect = op.get_bind().dialect.name
    if dialect == "sqlite":
        op.execute("DROP TRIGGER IF EXISTS audit_electronic_signatures_no_update")
        op.execute("DROP TRIGGER IF EXISTS audit_electronic_signatures_no_delete")
    elif dialect.startswith("postgres"):
        op.execute("DROP TRIGGER IF EXISTS audit_electronic_signatures_barrier "
                   "ON electronic_signatures")
    with op.batch_alter_table("tm_projects") as batch:
        for column in reversed(SIGNATURE_OPTION_COLUMNS):
            batch.drop_column(column)
    op.drop_index("ix_electronic_signatures_object",
                  table_name="electronic_signatures")
    op.drop_index("ix_electronic_signatures_project_id",
                  table_name="electronic_signatures")
    op.drop_index("ix_electronic_signatures_object_id",
                  table_name="electronic_signatures")
    op.drop_index("ix_electronic_signatures_object_type",
                  table_name="electronic_signatures")
    op.drop_index("ix_electronic_signatures_action",
                  table_name="electronic_signatures")
    op.drop_index("ix_electronic_signatures_meaning",
                  table_name="electronic_signatures")
    op.drop_index("ix_electronic_signatures_signed_at",
                  table_name="electronic_signatures")
    op.drop_index("ix_electronic_signatures_signer_user_id",
                  table_name="electronic_signatures")
    op.drop_table("electronic_signatures")
