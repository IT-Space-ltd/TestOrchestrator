"""collection idempotency: unique logical artifacts + test results

The buildbot reconcile path could collect the same execution twice when
two worker processes scanned the same DISPATCHED row in the same tick
window (observed live: every non-manifest artifact row and every parsed
test result exactly duplicated, insertion passes 30ms apart in identical
order). The collection claim is now an atomic compare-and-swap; these
constraints are the second line of defense for crash-replay windows.

Exact-key duplicate rows already present are provably redundant copies of
the same logical fact (same execution, same rel_path / same case identity
+ iteration + attempt): the migration keeps the earliest copy and removes
the rest so the constraint can be created. No count repair is attempted
beyond removing those exact duplicates — historical inflated aggregates
stay as recorded evidence of the defect window.

Revision: caed188da092
Revises: j7d8e9f0a1b2
"""
from alembic import op


revision = "caed188da092"
down_revision = "j7d8e9f0a1b2"
branch_labels = None
depends_on = None


def _dedupe(table, keycols, idcol="id"):
    """Delete exact-key duplicates keeping the earliest row. Portable
    across sqlite/postgresql via a correlated subquery on insertion
    order — string ids are uuid-like, so fall back to rowid ordering
    where available is not portable; instead keep the row whose id is
    smallest in the group (deterministic, content-irrelevant)."""
    cols = ", ".join(keycols)
    op.execute(
        f"DELETE FROM {table} WHERE {idcol} NOT IN ("
        f"  SELECT MIN({idcol}) FROM {table} GROUP BY {cols}"
        f")"
    )


def upgrade():
    _dedupe("artifacts", ["execution_id", "rel_path"])
    _dedupe("test_results",
            ["execution_id", "classname", "case_name", "iteration",
             "attempt"])
    with op.batch_alter_table("artifacts") as batch:
        batch.create_unique_constraint(
            "uq_artifacts_exec_rel", ["execution_id", "rel_path"])
    with op.batch_alter_table("test_results") as batch:
        batch.create_unique_constraint(
            "uq_testresults_identity",
            ["execution_id", "classname", "case_name", "iteration",
             "attempt"])


def downgrade():
    with op.batch_alter_table("test_results") as batch:
        batch.drop_constraint("uq_testresults_identity", type_="unique")
    with op.batch_alter_table("artifacts") as batch:
        batch.drop_constraint("uq_artifacts_exec_rel", type_="unique")
