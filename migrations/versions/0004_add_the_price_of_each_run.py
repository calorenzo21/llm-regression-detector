"""Add the Price its Variant declared to each Run, so Run history can derive its Estimated cost.

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-14

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: str | Sequence[str] | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# USD per million tokens. Nullable: the Runs stored before Prices existed have none
COLUMNS = ("price_input_usd_per_mtok", "price_output_usd_per_mtok")


def upgrade() -> None:
    for name in COLUMNS:
        op.add_column("runs", sa.Column(name, sa.Double(), nullable=True))


def downgrade() -> None:
    # Not in batch mode, for the reason 0002 gives: SQLite drops a column in place
    for name in reversed(COLUMNS):
        op.drop_column("runs", name)
