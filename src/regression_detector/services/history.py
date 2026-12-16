"""Use cases over Run history: migrate it, list it, and check it for drift."""

from ..domain.metrics import DriftConfig
from ..domain.models import RunSummary
from ..repositories.run_history import RunHistory
from .summaries import DriftCheck


def upgrade_run_history(history: RunHistory) -> str:
    """Apply the migrations Run history's database is missing, and return the latest revision."""
    return history.upgrade()


def list_runs(history: RunHistory, limit: int) -> list[RunSummary]:
    """The latest `limit` stored Runs, the oldest first."""
    return history.summaries(limit=limit)


def check_drift(history: RunHistory, config: DriftConfig) -> DriftCheck:
    """Drift as the moving average of accuracy over the last `config.window` complete stored Runs.

    An Incomplete run is left out: its accuracy covers only some of the cases.
    """
    summaries = history.summaries(limit=config.window, only_complete=True)
    return DriftCheck.of([run.accuracy for run in summaries], config)
