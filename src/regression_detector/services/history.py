"""Use cases over Run history: migrate it and list it."""

from ..domain.models import RunSummary
from ..repositories.run_history import RunHistory


def upgrade_run_history(history: RunHistory) -> str:
    """Apply the migrations Run history's database is missing, and return the latest revision."""
    return history.upgrade()


def list_runs(history: RunHistory, limit: int) -> list[RunSummary]:
    """The latest `limit` stored Runs, the oldest first."""
    return history.summaries(limit=limit)
