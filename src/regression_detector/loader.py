from .models import PromptConfig
from yaml import safe_load

def load_prompt(ruta: str) -> PromptConfig:
    with open(ruta) as f:
        raw = safe_load(f)
    return PromptConfig(**raw)