"""Use cases over Run history: migrate it, list it, write its latest Run as a Baseline file, and check it for drift."""

from pathlib import Path

from ..domain.metrics import DriftConfig, accuracy
from ..domain.models import RunSummary
from ..repositories.baseline_file import write_legacy_baseline
from ..repositories.run_history import RunHistory
from .summaries import DriftCheck, WrittenBaseline


def upgrade_run_history(history: RunHistory) -> str:
    """Apply the migrations Run history's database is missing, and return the latest revision."""
    return history.upgrade()


def list_runs(history: RunHistory, limit: int) -> list[RunSummary]:
    """The latest `limit` stored Runs, the oldest first."""
    return history.summaries(limit=limit)


def write_last_run_as_baseline(history: RunHistory, out: Path) -> WrittenBaseline | None:
    """Write the latest stored Run to `out` as a Baseline file, or None when no Run is stored."""
    run = history.latest_run()
    if run is None:
        return None
    write_legacy_baseline(run, out)
    return WrittenBaseline(path=out, run_id=run.id, accuracy=accuracy(run.result_cases))


def check_drift(history: RunHistory, config: DriftConfig) -> DriftCheck:
    """Drift as the moving average of accuracy over the last `config.window` stored Runs."""
    summaries = history.summaries(limit=config.window)
    return DriftCheck.of([run.accuracy for run in summaries], config)
