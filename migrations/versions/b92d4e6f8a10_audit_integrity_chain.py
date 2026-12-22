"""Delta-3 audit integrity chain

Revision ID: b92d4e6f8a10
Revises: a81f3c5d7e92
Create Date: 2026-12-20

Additive integrity schema: immutable seal and verification-report tables,
database-enforced mutation barriers, and the documented chain-starting record
that seals the complete pre-chain legacy range. Existing audit rows are never
rewritten except for the already-defined pre-chain marker on rows that cannot
participate in the new chain because they were written before hashes existed.
"""
from datetime import datetime, timezone
from types import SimpleNamespace

from alembic import op
import sqlalchemy as sa

from testorchestrator.audit_integrity import (
    ZERO_HASH, canonical_json, compute_record_hash,
    legacy_range_hash_and_count)

revision = "b92d4e6f8a10"
down_revision = "a81f3c5d7e92"
branch_labels = None
depends_on = None


def _create_tables():
    op.create_table(
        "audit_seals",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("seal_type", sa.String(length=16), nullable=False),
        sa.Column("last_sequence", sa.Integer(), nullable=False),
        sa.Column("last_hash", sa.String(length=64), nullable=False),
        sa.Column("record_count", sa.Integer(), nullable=False),
        sa.Column("sealed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("external_status", sa.String(length=32), nullable=False),
        sa.Column("external_reference", sa.String(length=512), nullable=False,
                  server_default=""),
        sa.Column("external_error", sa.Text(), nullable=False, server_default=""),
        sa.Column("seal_hash", sa.String(length=64), nullable=False),
        sa.Column("created_by_user_id", sa.Integer(), nullable=True),
        sa.Column("created_by_key", sa.String(length=64), nullable=False,
                  server_default="system"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("seal_hash", name="uq_audit_seals_hash"),
    )
    op.create_index("ix_audit_seals_seal_type", "audit_seals", ["seal_type"])
    op.create_index("ix_audit_seals_last_sequence", "audit_seals", ["last_sequence"])
    op.create_index("ix_audit_seals_created_by_user_id", "audit_seals",
                    ["created_by_user_id"])

    op.create_table(
        "audit_integrity_runs",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("trigger_source", sa.String(length=16), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("first_failing_sequence", sa.Integer(), nullable=True),
        sa.Column("failure_nature", sa.String(length=32), nullable=False,
                  server_default=""),
        sa.Column("failure_message", sa.Text(), nullable=False, server_default=""),
        sa.Column("checked_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_sequence", sa.Integer(), nullable=True),
        sa.Column("last_hash", sa.String(length=64), nullable=False, server_default=""),
        sa.Column("seal_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("external_status", sa.String(length=32), nullable=False,
                  server_default="not_configured"),
        sa.Column("created_by_user_id", sa.Integer(), nullable=True),
        sa.Column("created_by_key", sa.String(length=64), nullable=False,
                  server_default="system"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_audit_integrity_runs_trigger_source",
                    "audit_integrity_runs", ["trigger_source"])
    op.create_index("ix_audit_integrity_runs_status", "audit_integrity_runs", ["status"])
    op.create_index("ix_audit_integrity_runs_first_failing_sequence",
                    "audit_integrity_runs", ["first_failing_sequence"])


def _iter_legacy_rows(connection):
    """Stream pre-chain rows in id order without materialising the range."""
    selected = (connection.execution_options(stream_results=True)
                .execute(sa.text(
                    "SELECT id, occurred_at, username, event, detail, detail_full "
                    "FROM audit_events ORDER BY id"))
                .mappings().yield_per(1000))
    for row in selected:
        yield SimpleNamespace(**dict(row))


def _insert_chain_start(connection):
    # Rows written before T79 have no hash material and can never be chained
    # honestly. They become part of the sealed pre-chain range; their original
    # compatibility content remains byte-for-byte unchanged.
    connection.execute(sa.text(
        "UPDATE audit_events SET is_legacy = :legacy "
        "WHERE (sequence_no IS NULL OR record_hash = '') "
        "AND is_legacy <> :legacy"),
        {"legacy": True})
    legacy_hash, legacy_count = legacy_range_hash_and_count(
        _iter_legacy_rows(connection))
    highest = connection.execute(sa.text(
        "SELECT MAX(sequence_no) FROM audit_events")).scalar()
    sequence = 0 if highest is None else int(highest) + 1
    when = datetime.now(timezone.utc)
    detail = (f"Audit integrity chain started; {legacy_count} legacy pre-chain "
              f"record(s) sealed with SHA-256 {legacy_hash}.")
    changes = {
        "legacy_record_count": legacy_count,
        "legacy_range_sha256": legacy_hash,
        "chain_format": "audit-record-sha256-v1",
    }
    row = SimpleNamespace(
        sequence_no=sequence, occurred_at=when, actor_user_id=None,
        actor_key="system", event_code="audit.chain_started",
        object_type="audit_chain", object_id="chain-start", project_id="",
        outcome="success", source="system", request_id="", session_id="",
        token_id="", reason="", changes_json=canonical_json(changes),
        content_reference="legacy-pre-chain", content_hash=legacy_hash,
        detail_full=detail, detail=detail[:256], is_legacy=False,
        previous_hash=ZERO_HASH)
    record_hash = compute_record_hash(row, ZERO_HASH)
    connection.execute(sa.text("""
        INSERT INTO audit_events (
            occurred_at, username, event, detail, detail_full, sequence_no,
            actor_user_id, actor_key, event_code, object_type, object_id,
            project_id, outcome, source, request_id, session_id, token_id,
            reason, changes_json, content_reference, content_hash, is_legacy,
            previous_hash, record_hash
        ) VALUES (
            :occurred_at, 'system', 'audit.chain_started', :detail, :detail_full,
            :sequence_no, NULL, 'system', 'audit.chain_started', 'audit_chain',
            'chain-start', '', 'success', 'system', '', '', '', '', :changes_json,
            'legacy-pre-chain', :content_hash, :is_legacy, :previous_hash,
            :record_hash
        )
    """), {
        "occurred_at": when, "detail": detail[:256], "detail_full": detail,
        "sequence_no": sequence, "changes_json": canonical_json(changes),
        "content_hash": legacy_hash, "is_legacy": False,
        "previous_hash": ZERO_HASH, "record_hash": record_hash,
    })
    event_id = connection.execute(sa.text(
        "SELECT id FROM audit_events WHERE sequence_no = :sequence"),
        {"sequence": sequence}).scalar_one()
    connection.execute(sa.text("""
        INSERT INTO audit_actor_identities (
            audit_event_id, user_id, actor_key, username, display_name,
            pseudonymised
        ) VALUES (:event_id, NULL, 'system', 'system', 'System', :pseudo)
    """), {"event_id": event_id, "pseudo": False})

    next_sequence = connection.execute(sa.text(
        "SELECT next_sequence FROM audit_sequence_state WHERE id = 1")).scalar()
    required_next = sequence + 1
    if next_sequence is None:
        connection.execute(sa.text(
            "INSERT INTO audit_sequence_state (id, next_sequence) VALUES (1, :next)"),
            {"next": required_next})
    elif int(next_sequence) <= sequence:
        connection.execute(sa.text(
            "UPDATE audit_sequence_state SET next_sequence = :next WHERE id = 1"),
            {"next": required_next})


def _sqlite_barriers():
    statements = []
    for table in ("audit_events", "audit_event_values", "audit_seals",
                  "audit_integrity_runs"):
        for operation in ("UPDATE", "DELETE"):
            statements.append(
                f"CREATE TRIGGER audit_{table}_no_{operation.lower()} "
                f"BEFORE {operation} ON {table} FOR EACH ROW BEGIN "
                "SELECT RAISE(ABORT, 'audit records are immutable'); END")
    statements.append(
        "CREATE TRIGGER audit_actor_identities_no_delete BEFORE DELETE ON "
        "audit_actor_identities FOR EACH ROW BEGIN "
        "SELECT RAISE(ABORT, 'audit records are immutable'); END")
    statements.append(
        "CREATE TRIGGER audit_actor_identities_no_update BEFORE UPDATE ON "
        "audit_actor_identities FOR EACH ROW WHEN "
        "OLD.id IS NOT NEW.id OR "
        "OLD.audit_event_id IS NOT NEW.audit_event_id OR "
        "OLD.user_id IS NOT NEW.user_id BEGIN "
        "SELECT RAISE(ABORT, 'audit records are immutable'); END")
    for statement in statements:
        op.execute(statement)


def _postgres_barriers():
    op.execute("""
CREATE OR REPLACE FUNCTION audit_reject_mutation() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'audit records are immutable';
END;
$$ LANGUAGE plpgsql
""")
    op.execute("""
CREATE OR REPLACE FUNCTION audit_reject_identity_mutation() RETURNS trigger AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'audit records are immutable';
    END IF;
    IF OLD.id IS DISTINCT FROM NEW.id
       OR OLD.audit_event_id IS DISTINCT FROM NEW.audit_event_id
       OR OLD.user_id IS DISTINCT FROM NEW.user_id THEN
        RAISE EXCEPTION 'audit records are immutable';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql
""")
    for table in ("audit_events", "audit_event_values", "audit_seals",
                  "audit_integrity_runs"):
        op.execute(
            f"CREATE TRIGGER audit_{table}_barrier BEFORE UPDATE OR DELETE ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION audit_reject_mutation()")
    op.execute(
        "CREATE TRIGGER audit_actor_identities_barrier BEFORE UPDATE OR DELETE "
        "ON audit_actor_identities FOR EACH ROW EXECUTE FUNCTION "
        "audit_reject_identity_mutation()")
    # PostgreSQL's owner role may still bypass this nominal PUBLIC revocation,
    # so the trigger above is the database-enforced second barrier in every
    # installation. Installations that use a separate application role should
    # grant INSERT/SELECT only; the product never requires UPDATE/DELETE.
    for table in ("audit_events", "audit_event_values", "audit_actor_identities",
                  "audit_seals", "audit_integrity_runs"):
        op.execute(f"REVOKE UPDATE, DELETE ON {table} FROM PUBLIC")


def upgrade():
    _create_tables()
    _insert_chain_start(op.get_bind())
    if op.get_bind().dialect.name == "sqlite":
        _sqlite_barriers()
    elif op.get_bind().dialect.name.startswith("postgres"):
        _postgres_barriers()


def downgrade():
    if op.get_bind().dialect.name == "sqlite":
        for table in ("audit_events", "audit_event_values", "audit_seals",
                      "audit_integrity_runs"):
            for operation in ("update", "delete"):
                op.execute(f"DROP TRIGGER IF EXISTS audit_{table}_no_{operation}")
        op.execute("DROP TRIGGER IF EXISTS audit_actor_identities_no_update")
        op.execute("DROP TRIGGER IF EXISTS audit_actor_identities_no_delete")
    elif op.get_bind().dialect.name.startswith("postgres"):
        for table in ("audit_events", "audit_event_values", "audit_seals",
                      "audit_integrity_runs"):
            op.execute(f"DROP TRIGGER IF EXISTS audit_{table}_barrier ON {table}")
        op.execute("DROP TRIGGER IF EXISTS audit_actor_identities_barrier ON audit_actor_identities")
        op.execute("DROP FUNCTION IF EXISTS audit_reject_identity_mutation()")
        op.execute("DROP FUNCTION IF EXISTS audit_reject_mutation()")
    op.drop_index("ix_audit_integrity_runs_first_failing_sequence", table_name="audit_integrity_runs")
    op.drop_index("ix_audit_integrity_runs_status", table_name="audit_integrity_runs")
    op.drop_index("ix_audit_integrity_runs_trigger_source", table_name="audit_integrity_runs")
    op.drop_table("audit_integrity_runs")
    op.drop_index("ix_audit_seals_created_by_user_id", table_name="audit_seals")
    op.drop_index("ix_audit_seals_last_sequence", table_name="audit_seals")
    op.drop_index("ix_audit_seals_seal_type", table_name="audit_seals")
    op.drop_table("audit_seals")
