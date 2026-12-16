"""The report files a gate leaves behind for people and for scripts, and the Run file Promotion reads back."""

from pathlib import Path

from pydantic import ValidationError

from ..domain.records import GatedRun
from ..exceptions import ReportError, RunFileError
from .validation import describe


def write_report(path: Path, content: str) -> Path:
    """Write `content` to `path`, creating its directory, and return the path."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    except OSError as error:
        raise ReportError(f"Could not write the report to {path}: {error.strerror or error}.") from error
    return path


def remove_reports(*paths: Path) -> None:
    """Remove each report file in `paths` that exists, so a report never outlives the gate that wrote it."""
    for path in paths:
        if not path.is_file():
            continue
        try:
            path.unlink()
        except OSError as error:
            raise ReportError(f"Could not remove the previous report {path}: {error.strerror or error}.") from error


def read_run_file(path: Path) -> GatedRun:
    """The Candidate run in `path`, a JSON report the gate wrote. Raises RunFileError for any other file."""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError as error:
        raise RunFileError(f"{path} does not exist.") from error
    except OSError as error:
        raise RunFileError(f"Could not read {path}: {error.strerror}.") from error
    try:
        return GatedRun.model_validate_json(text)
    except ValidationError as error:
        raise RunFileError(f"{path} is not a JSON report written by gate:\n{describe(error)}") from error
