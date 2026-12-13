"""The Baseline as a JSON file: the Run a Candidate run is gated against in CI."""

from pathlib import Path

from ..domain.models import Run


def read_baseline(path: str) -> Run:
    return Run.model_validate_json(Path(path).read_text())


def write_baseline(run: Run, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(run.model_dump_json(indent=2))
