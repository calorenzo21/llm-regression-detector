"""Rename runs.dataset_version to dataset_hash, the name the Golden dataset's hash has everywhere else.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-13

"""

from collections.abc import Sequence

from alembic import op

revision: str = "0002"
down_revision: str | Sequence[str] | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Not in batch mode: on SQLite it rebuilds `runs` by dropping it, and with the
# foreign keys on, the drop cascades to every case result. SQLite renames a
# column in place, as Postgres does.


def upgrade() -> None:
    op.alter_column("runs", "dataset_version", new_column_name="dataset_hash")


def downgrade() -> None:
    op.alter_column("runs", "dataset_hash", new_column_name="dataset_version")
