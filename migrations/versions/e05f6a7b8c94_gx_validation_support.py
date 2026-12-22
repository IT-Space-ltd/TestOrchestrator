"""GX validation support evidence tables

Revision ID: e05f6a7b8c94
Revises: c04d5e6f7a82
Create Date: 2026-12-22

Additive only: installation verification results, exported configuration
baselines/comparisons, periodic-review reports and restore evidence reports.
"""
from alembic import op
import sqlalchemy as sa

revision = "e05f6a7b8c94"
down_revision = "c04d5e6f7a82"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "validation_installation_checks",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("manifest_path", sa.String(length=512), nullable=False,
                  server_default=""),
        sa.Column("manifest_sha256", sa.String(length=64), nullable=False,
                  server_default=""),
        sa.Column("checked_count", sa.Integer(), nullable=False,
                  server_default="0"),
        sa.Column("mismatch_count", sa.Integer(), nullable=False,
                  server_default="0"),
        sa.Column("missing_count", sa.Integer(), nullable=False,
                  server_default="0"),
        sa.Column("error", sa.Text(), nullable=False, server_default=""),
        sa.Column("details_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("actor_user_id", sa.Integer(), nullable=True),
        sa.Column("actor_key", sa.String(length=64), nullable=False,
                  server_default="system"),
        sa.Column("source", sa.String(length=16), nullable=False,
                  server_default="system"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["actor_user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    for name, cols in (
        ("ix_validation_installation_checks_status", ["status"]),
        ("ix_validation_installation_checks_actor_user_id", ["actor_user_id"]),
        ("ix_validation_installation_checks_created_at", ["created_at"]),
    ):
        op.create_index(name, "validation_installation_checks", cols)

    op.create_table(
        "validation_configuration_baselines",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False,
                  server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by_user_id", sa.Integer(), nullable=True),
        sa.Column("created_by_key", sa.String(length=64), nullable=False,
                  server_default="system"),
        sa.Column("product_version", sa.String(length=64), nullable=False,
                  server_default=""),
        sa.Column("build", sa.String(length=128), nullable=False,
                  server_default=""),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("content_json", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    for name, cols in (
        ("ix_validation_configuration_baselines_created_at", ["created_at"]),
        ("ix_validation_configuration_baselines_created_by_user_id",
         ["created_by_user_id"]),
        ("ix_validation_configuration_baselines_content_hash", ["content_hash"]),
    ):
        op.create_index(name, "validation_configuration_baselines", cols)

    op.create_table(
        "validation_configuration_comparisons",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("baseline_id", sa.String(length=32), nullable=True),
        sa.Column("baseline_name", sa.String(length=128), nullable=False,
                  server_default=""),
        sa.Column("baseline_hash", sa.String(length=64), nullable=False,
                  server_default=""),
        sa.Column("current_hash", sa.String(length=64), nullable=False),
        sa.Column("compared_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("actor_user_id", sa.Integer(), nullable=True),
        sa.Column("actor_key", sa.String(length=64), nullable=False,
                  server_default="system"),
        sa.Column("difference_count", sa.Integer(), nullable=False,
                  server_default="0"),
        sa.Column("differences_json", sa.Text(), nullable=False,
                  server_default="[]"),
        sa.Column("report_hash", sa.String(length=64), nullable=False),
        sa.ForeignKeyConstraint(["baseline_id"],
                                ["validation_configuration_baselines.id"]),
        sa.ForeignKeyConstraint(["actor_user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    for name, cols in (
        ("ix_validation_configuration_comparisons_baseline_id", ["baseline_id"]),
        ("ix_validation_configuration_comparisons_compared_at", ["compared_at"]),
        ("ix_validation_configuration_comparisons_actor_user_id",
         ["actor_user_id"]),
    ):
        op.create_index(name, "validation_configuration_comparisons", cols)

    op.create_table(
        "validation_periodic_reports",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("period_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("period_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("generated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("generated_by_user_id", sa.Integer(), nullable=True),
        sa.Column("generated_by_key", sa.String(length=64), nullable=False,
                  server_default="system"),
        sa.Column("content_json", sa.Text(), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.ForeignKeyConstraint(["generated_by_user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    for name, cols in (
        ("ix_validation_periodic_reports_period_start", ["period_start"]),
        ("ix_validation_periodic_reports_period_end", ["period_end"]),
        ("ix_validation_periodic_reports_generated_at", ["generated_at"]),
        ("ix_validation_periodic_reports_generated_by_user_id",
         ["generated_by_user_id"]),
        ("ix_validation_periodic_reports_content_hash", ["content_hash"]),
    ):
        op.create_index(name, "validation_periodic_reports", cols)

    op.create_table(
        "validation_restore_reports",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("restore_audit_event_id", sa.Integer(), nullable=True),
        sa.Column("mode", sa.String(length=16), nullable=False,
                  server_default=""),
        sa.Column("actor_user_id", sa.Integer(), nullable=True),
        sa.Column("actor_key", sa.String(length=64), nullable=False,
                  server_default="system"),
        sa.Column("restored_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("backup_created_at", sa.String(length=64), nullable=False,
                  server_default=""),
        sa.Column("backup_app_version", sa.String(length=64), nullable=False,
                  server_default=""),
        sa.Column("backup_db_revision", sa.String(length=128), nullable=False,
                  server_default=""),
        sa.Column("sections_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("skipped_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("attention_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("verification_run_id", sa.String(length=32), nullable=False,
                  server_default=""),
        sa.Column("verification_status", sa.String(length=16), nullable=False,
                  server_default="pending"),
        sa.Column("verification_finished_at", sa.DateTime(timezone=True),
                  nullable=True),
        sa.Column("verification_message", sa.Text(), nullable=False,
                  server_default=""),
        sa.Column("status", sa.String(length=16), nullable=False,
                  server_default="pending"),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["actor_user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    for name, cols in (
        ("ix_validation_restore_reports_restore_audit_event_id",
         ["restore_audit_event_id"]),
        ("ix_validation_restore_reports_actor_user_id", ["actor_user_id"]),
        ("ix_validation_restore_reports_restored_at", ["restored_at"]),
        ("ix_validation_restore_reports_verification_run_id",
         ["verification_run_id"]),
        ("ix_validation_restore_reports_verification_status",
         ["verification_status"]),
        ("ix_validation_restore_reports_status", ["status"]),
    ):
        op.create_index(name, "validation_restore_reports", cols)

    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        immutable_tables = (
            "validation_installation_checks",
            "validation_configuration_baselines",
            "validation_configuration_comparisons",
            "validation_periodic_reports",
        )
        for table in immutable_tables:
            for operation in ("UPDATE", "DELETE"):
                op.execute(
                    f"CREATE TRIGGER {table}_no_{operation.lower()} BEFORE {operation} "
                    f"ON {table} FOR EACH ROW BEGIN SELECT RAISE(ABORT, "
                    "'validation evidence is immutable'); END")
        op.execute(
            "CREATE TRIGGER validation_restore_reports_no_delete BEFORE DELETE "
            "ON validation_restore_reports FOR EACH ROW BEGIN SELECT RAISE(ABORT, "
            "'validation evidence is immutable'); END")
        op.execute(
            "CREATE TRIGGER validation_restore_reports_guarded_update BEFORE UPDATE "
            "ON validation_restore_reports FOR EACH ROW WHEN "
            "OLD.verification_status <> 'pending' OR "
            "OLD.id IS NOT NEW.id OR "
            "OLD.restore_audit_event_id IS NOT NEW.restore_audit_event_id OR "
            "OLD.mode IS NOT NEW.mode OR "
            "OLD.actor_user_id IS NOT NEW.actor_user_id OR "
            "OLD.actor_key IS NOT NEW.actor_key OR "
            "OLD.restored_at IS NOT NEW.restored_at OR "
            "OLD.backup_created_at IS NOT NEW.backup_created_at OR "
            "OLD.backup_app_version IS NOT NEW.backup_app_version OR "
            "OLD.backup_db_revision IS NOT NEW.backup_db_revision OR "
            "OLD.sections_json IS NOT NEW.sections_json OR "
            "OLD.skipped_json IS NOT NEW.skipped_json OR "
            "OLD.attention_json IS NOT NEW.attention_json OR "
            "OLD.created_at IS NOT NEW.created_at "
            "BEGIN SELECT RAISE(ABORT, 'validation evidence is immutable'); END")
    elif bind.dialect.name == "postgresql":
        immutable_tables = (
            "validation_installation_checks",
            "validation_configuration_baselines",
            "validation_configuration_comparisons",
            "validation_periodic_reports",
        )
        for table in immutable_tables:
            op.execute(
                f"CREATE TRIGGER {table}_barrier BEFORE UPDATE OR DELETE ON {table} "
                "FOR EACH ROW EXECUTE FUNCTION audit_reject_mutation()")
        op.execute("""
CREATE OR REPLACE FUNCTION validation_restore_report_mutation() RETURNS trigger AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'validation evidence is immutable';
    END IF;
    IF OLD.verification_status <> 'pending'
       OR NEW.id IS DISTINCT FROM OLD.id
       OR NEW.restore_audit_event_id IS DISTINCT FROM OLD.restore_audit_event_id
       OR NEW.mode IS DISTINCT FROM OLD.mode
       OR NEW.actor_user_id IS DISTINCT FROM OLD.actor_user_id
       OR NEW.actor_key IS DISTINCT FROM OLD.actor_key
       OR NEW.restored_at IS DISTINCT FROM OLD.restored_at
       OR NEW.backup_created_at IS DISTINCT FROM OLD.backup_created_at
       OR NEW.backup_app_version IS DISTINCT FROM OLD.backup_app_version
       OR NEW.backup_db_revision IS DISTINCT FROM OLD.backup_db_revision
       OR NEW.sections_json IS DISTINCT FROM OLD.sections_json
       OR NEW.skipped_json IS DISTINCT FROM OLD.skipped_json
       OR NEW.attention_json IS DISTINCT FROM OLD.attention_json
       OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
        RAISE EXCEPTION 'validation evidence is immutable';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
""")
        op.execute(
            "CREATE TRIGGER validation_restore_reports_barrier BEFORE UPDATE OR DELETE "
            "ON validation_restore_reports FOR EACH ROW EXECUTE FUNCTION "
            "validation_restore_report_mutation()")


def downgrade():
    # SQLite evidence tables carry protective triggers. Drop the tables (and
    # therefore their triggers) in reverse dependency order.
    for table in (
        "validation_restore_reports",
        "validation_periodic_reports",
        "validation_configuration_comparisons",
        "validation_configuration_baselines",
        "validation_installation_checks",
    ):
        op.drop_table(table)
