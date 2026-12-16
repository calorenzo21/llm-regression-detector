"""Rename case_results.summary_score to judge_score, the name the Judge's score has in the Baseline file and the reports.

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-16

"""

from collections.abc import Sequence

from alembic import op

revision: str = "0007"
down_revision: str | Sequence[str] | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Not in batch mode, for the reason 0002 gives: on SQLite it rebuilds case_results by dropping it, and the drop would
# cascade to every vote. SQLite renames a column in place, as Postgres does.


def upgrade() -> None:
    op.alter_column("case_results", "summary_score", new_column_name="judge_score")


def downgrade() -> None:
    op.alter_column("case_results", "judge_score", new_column_name="summary_score")
