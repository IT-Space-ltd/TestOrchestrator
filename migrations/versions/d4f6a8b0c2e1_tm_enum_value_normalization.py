"""Normalize legacy TM enum storage formats

Revision ID: d4f6a8b0c2e1
Revises: c3e7a91f5b24
Create Date: 2026-12-18

G-05 migration note — data migration only, no schema change and no deletion.
TM enum columns are defined by the migrations, browser forms, XML exchange
and REST API in terms of the lowercase enum member values (for example
``functional`` and ``ready_for_review``). SQLAlchemy's Python-enum default
instead wrote member names (``FUNCTIONAL``) before the runtime mapping was
corrected, while pre-D8 migrations/seeds and imports could contain lowercase
or display-format values. This migration canonicalizes existing rows to the
lowercase member values used by the current schema contract. Matching is
case-insensitive and treats spaces and hyphens as underscores; a small set of
legacy collapsed/display aliases (``nonfunctional``, ``parent/child``) is
included. Unknown values are deliberately left untouched for operator review
rather than being silently reclassified.

The original capitalization/format is not semantically meaningful and is not
restored by downgrade. Runtime behaviour is preserved: every rewritten value
is the same enum member in its canonical storage representation.
"""
from alembic import op
import sqlalchemy as sa

revision = "d4f6a8b0c2e1"
down_revision = "c3e7a91f5b24"
branch_labels = None
depends_on = None


ENUM_COLUMNS = {
    ("tm_projects", "status"): (
        "active", "on_hold", "closed", "archived"),
    ("tm_projects", "visibility"): ("private", "internal"),
    ("tm_test_cases", "execution_type"): ("manual", "automated", "both"),
    ("tm_test_cases", "importance"): ("high", "medium", "low"),
    ("tm_test_cases", "status"): (
        "draft", "ready_for_review", "in_review", "rework", "approved",
        "obsolete", "future"),
    ("tm_test_case_versions", "execution_type"): (
        "manual", "automated", "both"),
    ("tm_test_case_versions", "importance"): ("high", "medium", "low"),
    ("tm_test_case_relations", "relation_type"): (
        "related_to", "depends_on", "blocks", "duplicate_of"),
    ("tm_plans", "status"): ("draft", "active", "completed", "archived"),
    ("tm_builds", "state"): ("open", "closed"),
    ("tm_requirement_specifications", "type"): (
        "functional", "non_functional", "constraint", "interface", "other"),
    ("tm_requirement_specifications", "status"): (
        "draft", "valid", "implemented", "obsolete"),
    ("tm_requirements", "type"): (
        "functional", "non_functional", "constraint", "interface", "other"),
    ("tm_requirements", "status"): (
        "draft", "valid", "implemented", "not_testable", "obsolete"),
    ("tm_requirement_relations", "relation_type"): (
        "parent_child", "depends_on", "blocks", "related", "duplicate"),
    ("tm_executions", "status"): (
        "passed", "failed", "blocked", "skipped"),
    ("tm_executions", "origin"): ("manual", "automated", "import"),
    ("tm_execution_steps", "status"): (
        "passed", "failed", "blocked", "skipped"),
}

# Requirement priority is a string column rather than a SQLAlchemy enum, but
# legacy seeds/imports have the same case/format drift and the UI contract is
# this fixed lowercase set.
STRING_COLUMNS = {
    ("tm_requirements", "priority"): ("low", "medium", "high", "critical"),
}

FORMAT_ALIASES = {
    "parent_child": ("parent/child",),
}


def _format_key(value):
    return value.strip().lower().replace("-", "_").replace(" ", "_")


def _normalized_expression(column):
    trimmed = sa.func.trim(sa.cast(column, sa.Text))
    underscore_spaces = sa.func.replace(trimmed, " ", "_")
    underscore_hyphens = sa.func.replace(underscore_spaces, "-", "_")
    return sa.func.lower(underscore_hyphens)


def _normalize_column(connection, inspector, existing_tables, table_name,
                      column_name, values):
    if table_name not in existing_tables:
        return 0
    columns = {row["name"] for row in inspector.get_columns(table_name)}
    if column_name not in columns:
        return 0

    table = sa.table(table_name, sa.column(column_name, sa.String))
    column = table.c[column_name]
    normalized = _normalized_expression(column)
    rewritten = 0
    for canonical in values:
        keys = {canonical, canonical.replace("_", "")}
        keys.update(_format_key(alias)
                    for alias in FORMAT_ALIASES.get(canonical, ()))
        result = connection.execute(
            table.update()
            .values(**{column_name: canonical})
            .where(normalized.in_(sorted(keys)))
            .where(sa.cast(column, sa.Text) != canonical))
        rewritten += result.rowcount or 0
    return rewritten


def upgrade() -> None:
    connection = op.get_bind()
    inspector = sa.inspect(connection)
    existing_tables = set(inspector.get_table_names())
    rewritten = 0
    for (table_name, column_name), values in sorted(
            {**ENUM_COLUMNS, **STRING_COLUMNS}.items()):
        rewritten += _normalize_column(
            connection, inspector, existing_tables, table_name, column_name,
            values)
    if rewritten:
        print(f"tm enum normalization: canonicalized {rewritten} row value(s)")


def downgrade() -> None:
    # The source capitalization/format is not semantically meaningful and is
    # intentionally not restored; canonical values remain valid on downgrade.
    pass
