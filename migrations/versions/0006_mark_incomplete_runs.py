"""Mark each Run complete or incomplete: a provider failure can stop a Run, which keeps the cases scored before.

Every Run stored before this migration is complete: a Run that failed used to be stored not at all.

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-16

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006"
down_revision: str | Sequence[str] | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # The default fills the Runs stored before; every new Run sets it
    op.add_column("runs", sa.Column("complete", sa.Boolean(), nullable=False, server_default=sa.true()))


def downgrade() -> None:
    # Not in batch mode, for the reason 0002 gives: SQLite drops a column in place
    op.drop_column("runs", "complete")
