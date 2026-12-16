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
from ..domain.records import RunRecord
from ..exceptions import BaselineWriteError, SuiteFileError
from .validation import describe

BASELINE_FILE = "baseline.json"
# Bump it when the file's fields change, so an older Baseline asks for Promotion instead of failing to parse.
# Fields added as optional keep it: a Baseline without them still reads.
# 2: each case records a vote per repeat, and whether it is a Flaky case. Its Judge score came later, optional: a
#    Baseline without Judge scores reads with no Judge mean.
SCHEMA_VERSION = 2

# The file's keys in the order a reader wants them: what was measured and evaluated, the scores, the Footprint,
# then every case
_KEY_ORDER = (
    "schema_version",
    "suite",
    "variant",
    "run_id",
    "created_at",
    "source_commit",
    "accuracy",
    "categories",
    "judge_mean",
    "footprint",
    "cases",
)
# A case's keys: its outcome and the Judge's score, then the votes it comes from
_CASE_KEY_ORDER = (
    "case_id",
    "expected_category",
    "predicted_category",
    "success",
    "flaky",
    "judge_score",
    "difficulty",
    "votes",
)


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
    """Write `record` to `path` as a Baseline file. Raises BaselineWriteError when the file can't be written."""
    document = {"schema_version": SCHEMA_VERSION, **record.model_dump(mode="json")}
    document["cases"] = [{key: case[key] for key in _CASE_KEY_ORDER} for case in document["cases"]]
    ordered = {key: document[key] for key in _KEY_ORDER}
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(ordered, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    except OSError as error:
        raise BaselineWriteError(f"Could not write the Baseline to {path}: {error.strerror or error}.") from error
