"""Test Management user workspace fields (spec §7.2.2)

Revision ID: e4f5a6b7c8d9
Revises: d3e4f5a6b7c8
Create Date: 2026-12-15

Additive only. Existing users gain:

- tm_access = False — no Test Management access for existing users by
  default (spec 7.2.2); administrators imply access through their role.
- to_access = True — unchanged behaviour for the existing workspace.
- tm_role = "" — unset; the effective Test Management role falls back to
  the mapping rule (Admin/Test Manager system roles map to the TM Test
  Manager role).
- default_workspace = "" — no per-user override; the system default
  workspace applies.
- last_workspace = "" — nothing remembered yet (WS-03).
- notify_assignments = "in-app" — spec default.

Nothing about how users are created, authenticated, disabled or deleted
changes (spec §7.2 principle).
"""
from alembic import op
import sqlalchemy as sa

revision = "e4f5a6b7c8d9"
down_revision = "d3e4f5a6b7c8"
branch_labels = None
depends_on = None

_COLUMNS = [
    ("tm_access", sa.Boolean(), sa.text("0"), False),
    ("to_access", sa.Boolean(), sa.text("1"), True),
    ("tm_role", sa.String(32), sa.text("''"), ""),
    ("default_workspace", sa.String(16), sa.text("''"), ""),
    ("last_workspace", sa.String(16), sa.text("''"), ""),
    ("notify_assignments", sa.String(16), sa.text("'in-app'"), "in-app"),
]


def upgrade() -> None:
    from sqlalchemy import inspect as _inspect
    cols = {c["name"] for c in _inspect(op.get_bind()).get_columns("users")}
    with op.batch_alter_table("users") as batch:
        for name, typ, _server, pydefault in _COLUMNS:
            if name in cols:
                continue
            if isinstance(typ, sa.Boolean):
                server = "1" if pydefault else "0"
            else:
                server = f"'{pydefault}'"
            batch.add_column(sa.Column(
                name, typ, nullable=False,
                server_default=sa.text(server)))


def downgrade() -> None:
    with op.batch_alter_table("users") as batch:
        for name, _typ, _server, _py in _COLUMNS:
            batch.drop_column(name)
