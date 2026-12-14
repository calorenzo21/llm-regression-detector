"""Add the Suite, its version, the Variant's fingerprint and provider, and the source commit to each Run.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-14

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | Sequence[str] | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Nullable: the Runs stored before Suites existed have none of them
COLUMNS = ("suite", "suite_version", "variant_fingerprint", "provider", "source_commit")


def upgrade() -> None:
    for name in COLUMNS:
        op.add_column("runs", sa.Column(name, sa.Text(), nullable=True))


def downgrade() -> None:
    # Not in batch mode, for the reason 0002 gives: SQLite drops a column in place
    for name in reversed(COLUMNS):
        op.drop_column("runs", name)
