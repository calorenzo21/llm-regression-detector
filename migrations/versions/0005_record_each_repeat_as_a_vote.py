"""Record each repeat of a case as a vote, and whether the case is a Flaky case.

A case's prediction and its call's figures move to its votes: its prediction
is their majority, derived on read, and every vote is one call of the Footprint.
Each case stored before repeats ran once, so its one execution becomes its one
vote, and it is not flaky.

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-15

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005"
down_revision: str | Sequence[str] | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Not in batch mode, for the reason 0002 gives: SQLite adds and drops these
# columns in place, and rebuilding case_results would cascade to its votes.
MOVED_TO_THE_VOTES = ("predicted_category", "latency_ms", "input_tokens", "output_tokens")


def upgrade() -> None:
    op.create_table(
        "case_votes",
        sa.Column("run_id", sa.Text(), nullable=False),
        sa.Column("case_id", sa.Text(), nullable=False),
        sa.Column("repeat", sa.Integer(), nullable=False),
        sa.Column("category", sa.Text(), nullable=True),
        sa.Column("latency_ms", sa.Double(), nullable=True),
        sa.Column("input_tokens", sa.Integer(), nullable=True),
        sa.Column("output_tokens", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(
            ["run_id", "case_id"],
            ["case_results.run_id", "case_results.case_id"],
            name=op.f("fk_case_votes_run_id_case_results"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("run_id", "case_id", "repeat", name=op.f("pk_case_votes")),
    )
    op.execute(
        "INSERT INTO case_votes (run_id, case_id, repeat, category, latency_ms, input_tokens, output_tokens) "
        "SELECT run_id, case_id, 1, predicted_category, latency_ms, input_tokens, output_tokens FROM case_results"
    )
    # The default fills the cases stored before, each of one vote; every new case sets it
    op.add_column("case_results", sa.Column("flaky", sa.Boolean(), nullable=False, server_default=sa.false()))
    for name in MOVED_TO_THE_VOTES:
        op.drop_column("case_results", name)


def downgrade() -> None:
    # SQLite adds a NOT NULL column only with a default
    op.add_column("case_results", sa.Column("predicted_category", sa.Text(), nullable=False, server_default=""))
    op.add_column("case_results", sa.Column("latency_ms", sa.Double(), nullable=True))
    op.add_column("case_results", sa.Column("input_tokens", sa.Integer(), nullable=True))
    op.add_column("case_results", sa.Column("output_tokens", sa.Integer(), nullable=True))
    # A case keeps one execution: its first vote that agrees with whether it passed, so its
    # success still follows from its prediction, and its first repeat's figures
    op.execute(
        "UPDATE case_results SET "
        "predicted_category = COALESCE((SELECT v.category FROM case_votes v "
        "WHERE v.run_id = case_results.run_id AND v.case_id = case_results.case_id "
        "AND (v.category = case_results.expected_category) = case_results.success ORDER BY v.repeat LIMIT 1), ''), "
        "latency_ms = (SELECT v.latency_ms FROM case_votes v "
        "WHERE v.run_id = case_results.run_id AND v.case_id = case_results.case_id AND v.repeat = 1), "
        "input_tokens = (SELECT v.input_tokens FROM case_votes v "
        "WHERE v.run_id = case_results.run_id AND v.case_id = case_results.case_id AND v.repeat = 1), "
        "output_tokens = (SELECT v.output_tokens FROM case_votes v "
        "WHERE v.run_id = case_results.run_id AND v.case_id = case_results.case_id AND v.repeat = 1)"
    )
    op.drop_column("case_results", "flaky")
    op.drop_table("case_votes")
