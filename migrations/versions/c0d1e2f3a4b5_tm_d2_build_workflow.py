"""TM delta2 BLD/WFL: project author-approval workflow option

Revision ID: c0d1e2f3a4b5
Revises: b9c0d1e2f3a4
Create Date: 2026-12-17

Additive only: adds the per-project Delta-2 review-policy switches. The
server defaults are off, so upgraded installations keep their existing
approval behaviour until a project deliberately enables either option. The
pre-existing module-wide review.require_approved setting remains an
installation-level override in application code because additive migration
rules do not rewrite existing rows; projects may additionally opt in
individually. No existing rows are rewritten. Delta-2 report semantics
intentionally change the inactive-build default in application code:
reports now include inactive builds unless the new filter-out control is
selected; no stored report data is migrated because the change affects
query defaults only. The same application-level Delta-2 reconciliation
enforces the exact WFL review-transition graph in browser, bulk and REST
paths; no existing case status is rewritten by this migration.
"""
from alembic import op
import sqlalchemy as sa

revision = "c0d1e2f3a4b5"
down_revision = "b9c0d1e2f3a4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    from sqlalchemy import inspect as _inspect
    columns = {row["name"] for row in _inspect(op.get_bind()).get_columns(
        "tm_projects")}
    with op.batch_alter_table("tm_projects") as batch:
        if "opt_review_required" not in columns:
            batch.add_column(sa.Column(
                "opt_review_required", sa.Boolean(),
                nullable=False, server_default=sa.false()))
        if "opt_author_approval_disallowed" not in columns:
            batch.add_column(sa.Column(
                "opt_author_approval_disallowed", sa.Boolean(),
                nullable=False, server_default=sa.false()))


def downgrade() -> None:
    with op.batch_alter_table("tm_projects") as batch:
        batch.drop_column("opt_author_approval_disallowed")
        batch.drop_column("opt_review_required")
