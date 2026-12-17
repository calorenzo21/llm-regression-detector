"""A Suite's files: suite.yaml, the Golden dataset, the prompts and variant.yaml.

A file that is missing or malformed raises SuiteFileError, naming the file and
what is wrong with it.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from yaml import YAMLError, safe_load

from ..domain.models import Category, Dataset, DatasetCase, Price, PromptConfig
from ..domain.records import VariantRecord
from ..domain.suite import Parameters, PromotionDriftPolicy, Provider, Scorers, Suite, Thresholds, Variant
from ..exceptions import SuiteFileError
from .validation import describe

# Where Suites live, one directory each, relative to the working directory
SUITES_DIR = Path("suites")
SUITE_FILE = "suite.yaml"
GOLDEN_DATASET_FILE = "golden_dataset.jsonl"
VARIANT_FILE = "variant.yaml"


class _SuiteFile(BaseModel):
    """What suite.yaml declares."""

    model_config = ConfigDict(extra="forbid")

    # The Suite's directory name
    name: str
    categories: list[Category] = Field(min_length=1)
    scorers: Scorers
    thresholds: Thresholds = Field(default_factory=Thresholds)
    promotion_drift: PromotionDriftPolicy = Field(default_factory=PromotionDriftPolicy)
    # None leaves the Suite's default
    repeats: int | None = None


class _VariantFile(BaseModel):
    """What variant.yaml declares."""

    model_config = ConfigDict(extra="forbid")

    # Relative to the directory of the variant.yaml
    prompt: str
    provider: Provider
    model: str = Field(min_length=1)
    parameters: Parameters = Field(default_factory=Parameters)
    price: Price | None = None


def suite_directory(name: str) -> Path:
    """The directory of the Suite called `name`."""
    return SUITES_DIR / name


def load_suite(directory: Path) -> Suite:
    """The Suite in `directory`: its suite.yaml and its Golden dataset."""
    path = directory / SUITE_FILE
    if not path.is_file():
        raise SuiteFileError(f"There is no Suite in {directory}: {path} does not exist.")
    declared = _validated(_SuiteFile, _read_yaml(path), path)
    if declared.name != directory.name:
        raise SuiteFileError(f"{path} names the Suite {declared.name}, but its directory is {directory.name}.")
    dataset = load_dataset(str(directory / GOLDEN_DATASET_FILE))
    return _validated(
        Suite,
        {
            "name": declared.name,
            "categories": tuple(declared.categories),
            "scorers": declared.scorers,
            "thresholds": declared.thresholds,
            "promotion_drift": declared.promotion_drift,
            **({"repeats": declared.repeats} if declared.repeats is not None else {}),
            "golden_dataset": dataset,
        },
        path,
    )


def load_variant(path: Path) -> Variant:
    """The Variant `path` declares, with the content of its prompt file."""
    declared = _validated(_VariantFile, _read_yaml(path), path)
    return _validated(
        Variant,
        {
            "prompt_file": declared.prompt,
            "provider": declared.provider,
            "model": declared.model,
            "parameters": declared.parameters,
            "prompt": load_prompt(str(path.parent / declared.prompt)),
            "price": declared.price,
        },
        path,
    )


def load_recorded_variant(directory: Path, record: VariantRecord) -> Variant:
    """The Variant `record` describes, as the Baseline of the Suite in `directory` records it, with the content of its
    prompt file there.

    Raises SuiteFileError when the prompt file no longer holds what the
    Variant sent: its fingerprint would differ from the recorded one.
    """
    prompt_path = directory / record.prompt_file
    variant = _validated(
        Variant,
        {
            "prompt_file": record.prompt_file,
            "provider": record.provider,
            "model": record.model,
            "parameters": record.parameters,
            "prompt": load_prompt(str(prompt_path)),
            "price": record.price,
        },
        prompt_path,
    )
    if variant.fingerprint != record.fingerprint:
        raise SuiteFileError(
            f"{prompt_path} changed since the Baseline recorded its Variant (fingerprint {record.fingerprint[:12]} → "
            f"{variant.fingerprint[:12]}), so that Variant can't be run again."
        )
    return variant


def file_hash(path: str) -> str:
    """The hash of a file's exact content, which identifies the file.

    Unlike a version written by hand, it can't be forgotten or wrong: changing
    one comma changes it. A prompt once changed while its declared `version`
    still said 1.
    """
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load_prompt(path: str) -> PromptConfig:
    raw = _read_yaml(Path(path))
    content = {**raw, "hash": file_hash(path)} if isinstance(raw, dict) else raw
    return _validated(PromptConfig, content, Path(path))


def load_dataset(path: str) -> Dataset:
    cases: list[DatasetCase] = []
    for number, line in enumerate(_read_text(Path(path)).splitlines(), start=1):
        if not line.strip():
            continue
        try:
            cases.append(DatasetCase.model_validate_json(line))
        except ValidationError as error:
            raise SuiteFileError(f"{path} line {number} is not a valid case:\n{describe(error)}") from error
    return Dataset(hash=file_hash(path), cases=cases)


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError as error:
        raise SuiteFileError(f"{path} does not exist.") from error
    except OSError as error:
        raise SuiteFileError(f"Could not read {path}: {error.strerror}.") from error


def _read_yaml(path: Path) -> Any:
    text = _read_text(path)
    try:
        return safe_load(text)
    except YAMLError as error:
        raise SuiteFileError(f"{path} is not valid YAML: {error}") from error


def _validated[T: BaseModel](model: type[T], content: Any, path: Path) -> T:
    try:
        return model.model_validate(content)
    except ValidationError as error:
        raise SuiteFileError(f"{path} is malformed:\n{describe(error)}") from error
