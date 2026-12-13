"""The prompt files and the Golden dataset that a Run reads."""

from __future__ import annotations

import hashlib
from pathlib import Path

from yaml import safe_load

from ..domain.models import Dataset, DatasetCase, PromptConfig


def file_hash(path: str) -> str:
    """The hash of a file's exact content, which identifies the file.

    Unlike a version written by hand, it can't be forgotten or wrong: changing
    one comma changes it. A prompt once changed while its declared `version`
    still said 1.
    """
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load_prompt(path: str) -> PromptConfig:
    with open(path) as file:
        raw = safe_load(file)
    return PromptConfig(**raw, hash=file_hash(path))


def load_dataset(path: str) -> Dataset:
    cases: list[DatasetCase] = []
    with open(path) as file:
        for line in file:
            if line.strip():
                cases.append(DatasetCase.model_validate_json(line))
    return Dataset(hash=file_hash(path), cases=cases)
