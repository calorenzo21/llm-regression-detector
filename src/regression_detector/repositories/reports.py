"""The report files a gate leaves behind for people and for scripts."""

from pathlib import Path

from ..exceptions import ReportError


def write_report(path: Path, content: str) -> Path:
    """Write `content` to `path`, creating its directory, and return the path."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    except OSError as error:
        raise ReportError(f"Could not write the report to {path}: {error.strerror or error}.") from error
    return path
