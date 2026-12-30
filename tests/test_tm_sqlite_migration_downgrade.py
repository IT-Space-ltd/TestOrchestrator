"""SQLite migration rollback regression coverage."""

from pathlib import Path

import sqlalchemy as sa
from flask_migrate import downgrade, upgrade

from tests.conftest import make_app, sqlite_only

MIGRATIONS = str(Path(__file__).resolve().parent.parent / "migrations")
OPERATIONAL_LOG_REVISION = "d14e5f6a7b82"
PARENT_REVISION = "c03d4e5f6a71"
ENRICHED_COLUMNS = {
    "sequence_no", "instance_id", "product_version", "event_code",
    "outcome", "actor_user_id", "message_truncated", "message_full_hash",
    "previous_hash", "record_hash",
}
BASE_COLUMNS = {
    "id", "occurred_at", "severity", "component", "category",
    "project_id", "execution_id", "worker_id", "correlation_id", "source",
    "message", "details",
}


@sqlite_only
def test_operational_log_enrichment_downgrade_rebuilds_sqlite_table(tmp_path):
    """D-LNX-009: dropping actor_user_id must not leave its FK behind.

    SQLite cannot drop a foreign-key-bearing column with plain ALTER TABLE;
    the downgrade has to use Alembic's constraint-aware table rebuild while
    preserving the pre-existing log rows and unrelated indexes.
    """
    app = make_app(tmp_path, "operational-log-downgrade.db")
    database = tmp_path / "operational-log-downgrade.db"
    with app.app_context():
        upgrade(directory=MIGRATIONS, revision=OPERATIONAL_LOG_REVISION)

    engine = sa.create_engine(f"sqlite:///{database}")
    with engine.begin() as connection:
        before_count = connection.execute(sa.text(
            "SELECT COUNT(*) FROM operational_logs")).scalar()
        before_messages = [row[0] for row in connection.execute(sa.text(
            "SELECT message FROM operational_logs ORDER BY id"))]
        columns = {row[1] for row in connection.execute(sa.text(
            "PRAGMA table_info(operational_logs)"))}
        assert ENRICHED_COLUMNS <= columns

    with app.app_context():
        downgrade(directory=MIGRATIONS, revision=PARENT_REVISION)

    with engine.begin() as connection:
        columns = {row[1] for row in connection.execute(sa.text(
            "PRAGMA table_info(operational_logs)"))}
        assert BASE_COLUMNS <= columns
        assert columns.isdisjoint(ENRICHED_COLUMNS)
        foreign_keys = connection.execute(sa.text(
            "PRAGMA foreign_key_list(operational_logs)")).fetchall()
        assert all(row[2] != "users" or row[3] != "actor_user_id"
                   for row in foreign_keys)
        assert connection.execute(sa.text(
            "SELECT COUNT(*) FROM operational_logs")).scalar() == before_count
        messages = [row[0] for row in connection.execute(sa.text(
            "SELECT message FROM operational_logs ORDER BY id"))]
        assert messages == before_messages
        indexes = {row[1] for row in connection.execute(sa.text(
            "PRAGMA index_list(operational_logs)"))}
        assert "ix_operational_logs_occurred_at" in indexes
        assert "ix_operational_logs_actor_user_id" not in indexes
    engine.dispose()


@sqlite_only
def test_sqlite_rollback_chain_reaches_collection_idempotency_parent(tmp_path):
    """The shipped idempotency tests downgrade the whole chain to j7d8e9f0a1b2.

    D-LNX-009 interrupted that rollback at the operational-log revision. Keep
    an end-to-end regression here so recovery tooling cannot regress behind
    migration-boundary unit tests.
    """
    app = make_app(tmp_path, "rollback-chain.db")
    database = tmp_path / "rollback-chain.db"
    with app.app_context():
        upgrade(directory=MIGRATIONS)
        downgrade(directory=MIGRATIONS, revision="j7d8e9f0a1b2")

    engine = sa.create_engine(f"sqlite:///{database}")
    with engine.begin() as connection:
        revision = connection.execute(sa.text(
            "SELECT version_num FROM alembic_version")).scalar()
        assert revision == "j7d8e9f0a1b2"
        tables = {row[0] for row in connection.execute(sa.text(
            "SELECT name FROM sqlite_master WHERE type='table'"))}
        assert "operational_logs" in tables
        assert "operational_log_sequence_state" not in tables
    engine.dispose()


@sqlite_only
def test_framework_project_discovery_downgrade_rebuilds_fk_column(tmp_path):
    """Neighbor audit: framework discovery has the same FK-drop shape."""
    app = make_app(tmp_path, "framework-discovery-downgrade.db")
    database = tmp_path / "framework-discovery-downgrade.db"
    with app.app_context():
        upgrade(directory=MIGRATIONS, revision="b7c8d9e0f1a2")
        downgrade(directory=MIGRATIONS, revision="a2b3c4d5e6f7")

    engine = sa.create_engine(f"sqlite:///{database}")
    with engine.begin() as connection:
        columns = {row[1] for row in connection.execute(sa.text(
            "PRAGMA table_info(discovered_items)"))}
        assert "framework_project_id" not in columns
        tables = {row[0] for row in connection.execute(sa.text(
            "SELECT name FROM sqlite_master WHERE type='table'"))}
        assert "framework_projects" not in tables
    engine.dispose()
