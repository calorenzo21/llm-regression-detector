"""The Baseline file: the approved Run each Candidate run of a Suite is gated against.

A Suite's Baseline is `baseline.json` in its directory, committed with it
(ADR-0002). Its schema is versioned: a file of another schema version can't be
compared with, and only a Promotion replaces it.
"""

import json
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from ..domain.baseline_gate import OutdatedBaseline
from ..domain.models import Run
from ..domain.records import RunRecord
from ..exceptions import SuiteFileError
from .validation import describe

BASELINE_FILE = "baseline.json"
# Bump it when the file's fields change, so an older Baseline asks for Promotion instead of failing to parse
SCHEMA_VERSION = 1

# The file's keys in the order a reader wants them: what was measured and evaluated, the scores, then every case
_KEY_ORDER = ("schema_version", "suite", "variant", "run_id", "created_at", "source_commit", "accuracy", "categories", "cases")


def read_baseline(path: Path) -> RunRecord | OutdatedBaseline | None:
    """The Baseline in `path`: None when there is no such file, and OutdatedBaseline for one of another schema version.

    Raises SuiteFileError for a file that doesn't parse.
    """
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    try:
        document: Any = json.loads(text)
    except json.JSONDecodeError as error:
        raise SuiteFileError(f"{path} is not valid JSON: {error}") from error
    if not isinstance(document, dict):
        raise SuiteFileError(f"{path} is malformed: a Baseline is a JSON object.")
    if document.get("schema_version") != SCHEMA_VERSION:
        return OutdatedBaseline(schema_version=document.get("schema_version"))
    try:
        return RunRecord.model_validate(document)
    except ValidationError as error:
        raise SuiteFileError(f"{path} is malformed:\n{describe(error)}") from error


def write_baseline(record: RunRecord, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    document = {"schema_version": SCHEMA_VERSION, **record.model_dump(mode="json")}
    ordered = {key: document[key] for key in _KEY_ORDER}
    path.write_text(json.dumps(ordered, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def read_legacy_baseline(path: str) -> Run:
    """The pre-Suite Baseline file that compare-baseline reads, until the gate replaces it."""
    return Run.model_validate_json(Path(path).read_text())


def write_legacy_baseline(run: Run, path: Path) -> None:
    """Write `run` as the pre-Suite Baseline file, as export-baseline does until Promotion replaces it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(run.model_dump_json(indent=2))
