from __future__ import annotations

import hashlib
from pathlib import Path

from yaml import safe_load

from ..domain.models import Dataset, DatasetCase, PromptConfig


def file_hash(ruta: str) -> str:
    """Versión de un artefacto = hash de su contenido exacto.

    A diferencia de un campo de versión manual, no se puede olvidar ni mentir:
    cambiar una coma cambia el hash (lección del demo A, donde el prompt
    cambió y el campo `version` manual siguió diciendo 1).
    """
    return hashlib.sha256(Path(ruta).read_bytes()).hexdigest()


def load_prompt(ruta: str) -> PromptConfig:
    with open(ruta) as f:
        raw = safe_load(f)
    return PromptConfig(**raw, hash=file_hash(ruta))


def load_dataset(ruta: str) -> Dataset:
    cases: list[DatasetCase] = []
    with open(ruta) as f:
        for line in f:
            if line.strip():
                cases.append(DatasetCase.model_validate_json(line))
    return Dataset(hash=file_hash(ruta), cases=cases)


# Alias retrocompatible con scripts anteriores
get_hash_from_dataset = file_hash
