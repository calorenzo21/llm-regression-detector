"""The Baseline as a JSON file: the Run a Candidate run is gated against in CI."""

from pathlib import Path

from ..domain.models import EvalRun


def read_baseline(path: str) -> EvalRun:
    return EvalRun.model_validate_json(Path(path).read_text())


def write_baseline(run: EvalRun, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(run.model_dump_json(indent=2))
