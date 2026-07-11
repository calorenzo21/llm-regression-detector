from .models import PromptConfig
from yaml import safe_load
from .models import DatasetCase

def load_prompt(ruta: str) -> PromptConfig:
    with open(ruta) as f:
        raw = safe_load(f)
    return PromptConfig(**raw)

def load_dataset(ruta: str) -> list[DatasetCase]:
    cases: list[DatasetCase] = []
    with open(ruta) as f:
        for line in f:
            if line.isalpha:
                cases.append(DatasetCase.model_validate_json(line))
    return cases