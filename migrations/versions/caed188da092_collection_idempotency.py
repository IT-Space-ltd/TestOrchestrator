"""collection idempotency: unique logical artifacts + test results

The buildbot reconcile path could collect the same execution twice when
two worker processes scanned the same DISPATCHED row in the same tick
window (observed live: duplicate rows 30ms apart in identical order).
The collection claim is now an atomic compare-and-swap; these
constraints are the second line of defense for crash-replay windows.

Duplicate-resolution policy — NEVER blind:
- artifacts: rows sharing (execution_id, rel_path) are exact duplicates
  only when kind, sha256 and size all match; those collapse to the
  earliest row. If any same-key group disagrees on content the
  migration REFUSES with actionable diagnostics — the rows are
  evidence of genuinely different collection passes, not noise, and
  only an operator can adjudicate them.
- test_results: legacy rows predate source_rel (they migrate with
  source_rel=''); same-key groups collapse only when status, duration
  and message also match. Conflicting groups refuse the migration.
- rows differing in iteration/attempt are legitimate repeated
  occurrences — never considered duplicates.

Historical aggregates: report/chart rollups computed during the defect
window are stored values derived from the duplicated rows; removing
exact duplicates does NOT retroactively correct them, and nothing here
implies otherwise.

Revision: caed188da092
Revises: j7d8e9f0a1b2
"""
import sqlalchemy as sa
from alembic import op


revision = "caed188da092"
down_revision = "j7d8e9f0a1b2"
branch_labels = None
depends_on = None


def _conflicts(table, keycols, contentcols):
    """Same-key groups whose meaningful content disagrees."""
    cols = ", ".join(keycols)
    distincts = ", ".join(
        f"COUNT(DISTINCT {c})" for c in contentcols)
    having = " OR ".join(
        f"COUNT(DISTINCT {c}) > 1" for c in contentcols)
    rows = op.get_bind().execute(sa.text(
        f"SELECT {cols}, COUNT(*) AS n FROM {table} "
        f"GROUP BY {cols} HAVING COUNT(*) > 1 AND ({having}) "
        f"LIMIT 5")).fetchall()
    return rows


def upgrade():
    bind = op.get_bind()
    # sqlite has no IS NOT DISTINCT FROM — use a portable dedupe written
    # with plain equality plus NULL-tolerant comparisons handled below.
    is_sqlite = bind.dialect.name == "sqlite"

    # -- refuse on conflicting same-key artifact rows ----------------
    akeys = ["execution_id", "rel_path"]
    acontent = ["kind", "sha256", "size"]
    rows = _conflicts("artifacts", akeys, acontent)
    if rows:
        sample = "; ".join(
            f"exec={r[0][:8]} rel={str(r[1])[:60]} n={r[-1]}"
            for r in rows)
        raise RuntimeError(
            "migration caed188da092 refused: artifact rows share "
            "(execution_id, rel_path) but differ in kind/sha256/size — "
            "these are distinct collection passes, not duplicates. "
            f"Adjudicate manually, then retry. Sample: {sample}")
    # -- refuse on conflicting same-key test result rows -------------
    tkeys = ["execution_id", "classname", "case_name", "iteration",
             "attempt"]
    tcontent = ["status", "duration_s", "message"]
    rows = _conflicts("test_results", tkeys, tcontent)
    if rows:
        sample = "; ".join(
            f"exec={r[0][:8]} case={str(r[2])[:40]} n={r[-1]}"
            for r in rows)
        raise RuntimeError(
            "migration caed188da092 refused: test result rows share "
            "identity but differ in status/duration/message — not "
            f"safe to collapse automatically. Sample: {sample}")

    # -- exact-duplicate collapse (portable pairwise anti-join) ------
    for table, keys, content in (("artifacts", akeys, acontent),
                                 ("test_results", tkeys, tcontent)):
        eq = " AND ".join(
            (f"{table}.{c} = b.{c}" if is_sqlite else
             f"{table}.{c} IS NOT DISTINCT FROM b.{c}")
            for c in keys + content)
        op.execute(sa.text(
            f"DELETE FROM {table} WHERE EXISTS ("
            f"  SELECT 1 FROM {table} b WHERE {eq} "
            f"AND b.id < {table}.id)"))

    # -- source_rel column + constraints ------------------------------
    with op.batch_alter_table("test_results") as batch:
        batch.add_column(sa.Column(
            "source_rel", sa.String(512), nullable=False,
            server_default=""))
    with op.batch_alter_table("artifacts") as batch:
        batch.create_unique_constraint(
            "uq_artifacts_exec_rel", ["execution_id", "rel_path"])
    with op.batch_alter_table("test_results") as batch:
        batch.create_unique_constraint(
            "uq_testresults_identity",
            ["execution_id", "source_rel", "classname", "case_name",
             "iteration", "attempt"])
    with op.batch_alter_table("test_results") as batch:
        batch.alter_column("source_rel", server_default=None)


def downgrade():
    with op.batch_alter_table("test_results") as batch:
        batch.drop_constraint("uq_testresults_identity", type_="unique")
        batch.drop_column("source_rel")
    with op.batch_alter_table("artifacts") as batch:
        batch.drop_constraint("uq_artifacts_exec_rel", type_="unique")
