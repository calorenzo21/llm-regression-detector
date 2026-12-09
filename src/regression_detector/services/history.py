"""Use cases over Run history: list it, write its latest Run as a Baseline file, and check it for drift."""

from pathlib import Path

from ..domain.metrics import DriftConfig, accuracy
from ..domain.models import RunSummary
from ..repositories import run_history
from ..repositories.baseline_file import write_baseline
from .summaries import DriftCheck, WrittenBaseline


def list_runs(db_path: str, limit: int) -> list[RunSummary]:
    """The latest `limit` stored Runs, the oldest first."""
    return run_history.get_run_summaries(run_history.connect(db_path), limit=limit)


def write_last_run_as_baseline(db_path: str, out: Path) -> WrittenBaseline | None:
    """Write the latest stored Run to `out` as a Baseline file, or None when no Run is stored."""
    run = run_history.get_last_run(run_history.connect(db_path))
    if run is None:
        return None
    write_baseline(run, out)
    return WrittenBaseline(path=out, run_id=run.id, accuracy=accuracy(run.result_cases))


def check_drift(db_path: str, config: DriftConfig) -> DriftCheck:
    """Drift as the moving average of accuracy over the last `config.window` stored Runs."""
    summaries = run_history.get_run_summaries(run_history.connect(db_path), limit=config.window)
    return DriftCheck.of([run.accuracy for run in summaries], config)
