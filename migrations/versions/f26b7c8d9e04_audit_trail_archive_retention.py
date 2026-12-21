"""Audit-trail verified archive retention path

Revision ID: f26b7c8d9e04
Revises: e15f6a7b8c93
Create Date: 2026-12-20

Adds exact row identity metadata to verified archive evidence and the
transaction-local permit tables used by the single authorized audit-table
removal path. SQLite delete barriers are replaced with conditional versions
that admit only rows proven to belong to a verified audit-trail archive batch;
all update barriers and all seal/verification barriers remain unchanged.
PostgreSQL receives the equivalent trigger logic plus a narrow security-definer
batch deletion function so least-privilege application roles still need no
DELETE grant on audit tables. Archive batch rows themselves become immutable
terminal evidence after insertion.
"""
from alembic import op
import sqlalchemy as sa

revision = "f26b7c8d9e04"
down_revision = "e15f6a7b8c93"
branch_labels = None
depends_on = None


SQLITE_PERMITTED_TEMPLATE = """
EXISTS (SELECT 1 FROM audit_archive_delete_permit_rows permit_rows
JOIN audit_archive_delete_permits permits
ON permits.token = permit_rows.token
JOIN operational_log_archives archives
ON archives.id = permits.archive_id
WHERE permit_rows.audit_event_id = {id_expression}
AND archives.category = 'audit-trail'
AND archives.status = 'verified'
AND archives.row_count = permits.row_count
AND (',' || archives.row_ids_csv || ',') LIKE
('%,' || {id_expression} || ',%'))
"""


def _sqlite_condition(id_expression: str) -> str:
    return " ".join(SQLITE_PERMITTED_TEMPLATE.format(
        id_expression=id_expression).split())


def _add_archive_columns():
    with op.batch_alter_table("operational_log_archives", schema=None) as batch_op:
        batch_op.add_column(sa.Column("first_row_id", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("last_row_id", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column(
            "row_ids_csv", sa.Text(), nullable=False, server_default=""))


def _create_permit_tables():
    op.create_table(
        "audit_archive_delete_permits",
        sa.Column("token", sa.String(length=32), nullable=False),
        sa.Column("archive_id", sa.String(length=32), nullable=False),
        sa.Column("row_count", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("token"),
    )
    op.create_index("ix_audit_archive_delete_permits_archive_id",
                    "audit_archive_delete_permits", ["archive_id"])
    op.create_table(
        "audit_archive_delete_permit_rows",
        sa.Column("token", sa.String(length=32), nullable=False),
        sa.Column("audit_event_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["token"], ["audit_archive_delete_permits.token"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("token", "audit_event_id"),
    )


def _sqlite_barriers():
    replacements = (
        ("audit_events", "OLD.id"),
        ("audit_event_values", "OLD.audit_event_id"),
        ("audit_actor_identities", "OLD.audit_event_id"),
    )
    for table, id_expression in replacements:
        trigger = (f"audit_{table}_no_delete" if table != "audit_actor_identities"
                   else "audit_actor_identities_no_delete")
        op.execute(f"DROP TRIGGER IF EXISTS {trigger}")
        op.execute(
            f"CREATE TRIGGER {trigger} BEFORE DELETE ON {table} FOR EACH ROW "
            f"WHEN NOT {_sqlite_condition(id_expression)} BEGIN "
            "SELECT RAISE(ABORT, 'audit records are immutable'); END")
    for operation in ("UPDATE", "DELETE"):
        op.execute(
            f"CREATE TRIGGER operational_log_archives_no_{operation.lower()} "
            f"BEFORE {operation} ON operational_log_archives FOR EACH ROW BEGIN "
            "SELECT RAISE(ABORT, 'operational log integrity records are immutable'); "
            "END")


def _postgres_functions():
    op.execute("""
CREATE OR REPLACE FUNCTION audit_archive_delete_permitted(event_id integer)
RETURNS boolean LANGUAGE plpgsql STABLE AS $$
BEGIN
    RETURN EXISTS (
        SELECT 1
        FROM audit_archive_delete_permit_rows permit_rows
        JOIN audit_archive_delete_permits permits
          ON permits.token = permit_rows.token
        JOIN operational_log_archives archives
          ON archives.id = permits.archive_id
        WHERE permit_rows.audit_event_id = event_id
          AND archives.category = 'audit-trail'
          AND archives.status = 'verified'
          AND archives.row_count = permits.row_count
          AND (',' || archives.row_ids_csv || ',') LIKE
              ('%,' || event_id::text || ',%')
    );
END;
$$;
""")
    op.execute("""
CREATE OR REPLACE FUNCTION audit_reject_mutation() RETURNS trigger AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        IF TG_TABLE_NAME = 'audit_events'
           AND audit_archive_delete_permitted(OLD.id) THEN
            RETURN OLD;
        END IF;
        IF TG_TABLE_NAME = 'audit_event_values'
           AND audit_archive_delete_permitted(OLD.audit_event_id) THEN
            RETURN OLD;
        END IF;
    END IF;
    RAISE EXCEPTION 'audit records are immutable';
END;
$$ LANGUAGE plpgsql
""")
    op.execute("""
CREATE OR REPLACE FUNCTION audit_reject_identity_mutation() RETURNS trigger AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        IF audit_archive_delete_permitted(OLD.audit_event_id) THEN
            RETURN OLD;
        END IF;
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
    op.execute("""
CREATE OR REPLACE FUNCTION audit_archive_delete_batch(
    p_token text, p_archive_id text, p_event_ids_csv text,
    p_expected_count integer
) RETURNS integer
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    event_ids integer[];
    distinct_count integer;
    archive_matches integer;
    matched_events integer;
    deleted_events integer;
BEGIN
    IF p_expected_count < 1 OR p_token !~ '^[0-9a-f]{32}$' THEN
        RAISE EXCEPTION 'invalid audit archive deletion permit';
    END IF;
    IF p_event_ids_csv !~ '^[0-9]+(,[0-9]+)*$' THEN
        RAISE EXCEPTION 'invalid audit archive event-id list';
    END IF;
    event_ids := string_to_array(p_event_ids_csv, ',')::integer[];
    SELECT COUNT(DISTINCT id) INTO distinct_count
    FROM unnest(event_ids) AS id;
    IF distinct_count <> p_expected_count THEN
        RAISE EXCEPTION 'audit archive event-id count mismatch';
    END IF;
    SELECT COUNT(*) INTO archive_matches
    FROM operational_log_archives
    WHERE id = p_archive_id
      AND category = 'audit-trail'
      AND status = 'verified'
      AND row_count = p_expected_count
      AND row_ids_csv = p_event_ids_csv;
    IF archive_matches <> 1 THEN
        RAISE EXCEPTION 'verified audit archive evidence does not match deletion batch';
    END IF;
    INSERT INTO audit_archive_delete_permits (
        token, archive_id, row_count, created_at
    ) VALUES (p_token, p_archive_id, p_expected_count, now());
    INSERT INTO audit_archive_delete_permit_rows (token, audit_event_id)
    SELECT p_token, unnest(event_ids);
    SELECT COUNT(*) INTO matched_events
    FROM audit_events WHERE id = ANY(event_ids);
    IF matched_events <> p_expected_count THEN
        RAISE EXCEPTION 'audit archive batch no longer matches live audit rows';
    END IF;
    DELETE FROM audit_event_values WHERE audit_event_id = ANY(event_ids);
    DELETE FROM audit_actor_identities WHERE audit_event_id = ANY(event_ids);
    DELETE FROM audit_events WHERE id = ANY(event_ids);
    GET DIAGNOSTICS deleted_events = ROW_COUNT;
    IF deleted_events <> p_expected_count THEN
        RAISE EXCEPTION 'authorized audit archive deletion count mismatch';
    END IF;
    DELETE FROM audit_archive_delete_permit_rows WHERE token = p_token;
    DELETE FROM audit_archive_delete_permits WHERE token = p_token;
    RETURN deleted_events;
END;
$$;
""")
    op.execute("REVOKE ALL ON FUNCTION audit_archive_delete_batch(text, text, text, integer) FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION audit_archive_delete_batch(text, text, text, integer) TO PUBLIC")


def _postgres_barriers():
    _postgres_functions()
    op.execute(
        "CREATE TRIGGER operational_log_archives_barrier BEFORE UPDATE OR DELETE "
        "ON operational_log_archives FOR EACH ROW EXECUTE FUNCTION "
        "operational_log_reject_mutation()")
    for table in ("operational_log_archives", "audit_archive_delete_permits",
                  "audit_archive_delete_permit_rows"):
        op.execute(f"REVOKE UPDATE, DELETE ON {table} FROM PUBLIC")
    for table in ("audit_archive_delete_permits",
                  "audit_archive_delete_permit_rows"):
        op.execute(f"REVOKE INSERT ON {table} FROM PUBLIC")


def upgrade():
    _add_archive_columns()
    _create_permit_tables()
    dialect = op.get_bind().dialect.name
    if dialect == "sqlite":
        _sqlite_barriers()
    elif dialect.startswith("postgres"):
        _postgres_barriers()


def downgrade():
    # Downgrades are recovery-only in this project; removing the controlled
    # retention path restores the stricter unconditional barriers before
    # dropping its control tables and additive archive metadata.
    dialect = op.get_bind().dialect.name
    if dialect == "sqlite":
        op.execute("DROP TRIGGER IF EXISTS operational_log_archives_no_update")
        op.execute("DROP TRIGGER IF EXISTS operational_log_archives_no_delete")
        for table in ("audit_events", "audit_event_values",
                      "audit_actor_identities"):
            trigger = (f"audit_{table}_no_delete" if table != "audit_actor_identities"
                       else "audit_actor_identities_no_delete")
            op.execute(f"DROP TRIGGER IF EXISTS {trigger}")
            op.execute(
                f"CREATE TRIGGER {trigger} BEFORE DELETE ON {table} FOR EACH ROW BEGIN "
                "SELECT RAISE(ABORT, 'audit records are immutable'); END")
    elif dialect.startswith("postgres"):
        op.execute("DROP TRIGGER IF EXISTS operational_log_archives_barrier ON operational_log_archives")
        op.execute("DROP FUNCTION IF EXISTS audit_archive_delete_batch(text, text, text, integer)")
        op.execute("DROP FUNCTION IF EXISTS audit_archive_delete_permitted(integer)")
        op.execute("""
CREATE OR REPLACE FUNCTION audit_reject_mutation() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'audit records are immutable';
END;
$$ LANGUAGE plpgsql
""")
    op.drop_table("audit_archive_delete_permit_rows")
    op.drop_index("ix_audit_archive_delete_permits_archive_id",
                  table_name="audit_archive_delete_permits")
    op.drop_table("audit_archive_delete_permits")
    with op.batch_alter_table("operational_log_archives", schema=None) as batch_op:
        batch_op.drop_column("row_ids_csv")
        batch_op.drop_column("last_row_id")
        batch_op.drop_column("first_row_id")
