"""Punto único de acceso al LLM (refactor R1 de la hoja de ruta).

Toda llamada estructurada al modelo pasa por aquí: clasificador y judge
comparten la misma mecánica (schema como `format`, temperatura 0,
parseo validado y métricas de la llamada). Cambiar de proveedor = tocar
solo este módulo.
"""

from time import perf_counter

from ollama import chat
from pydantic import BaseModel

from .models import CallStats, Messages


def structured_chat[T: BaseModel](
    model: str,
    messages: list[Messages],
    output_model: type[T],
    temperature: float = 0,
) -> tuple[T, CallStats]:
    start = perf_counter()
    response = chat(
        model=model,
        messages=messages,
        format=output_model.model_json_schema(),
        options={"temperature": temperature},
    )
    wall_ms = (perf_counter() - start) * 1000

    # Empty content fails validation just as a missing one would
    parsed = output_model.model_validate_json(response.message.content or "")

    # Ollama reporta la duración real en nanosegundos; el reloj de pared es el fallback
    total_ns = getattr(response, "total_duration", None)
    stats = CallStats(
        latency_ms=(total_ns / 1_000_000) if total_ns else wall_ms,
        input_tokens=getattr(response, "prompt_eval_count", None),
        output_tokens=getattr(response, "eval_count", None),
    )
    return parsed, stats
