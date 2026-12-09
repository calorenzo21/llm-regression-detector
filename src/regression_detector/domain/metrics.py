"""Métricas puras sobre resultados de eval. Sin I/O, sin LLM: solo cálculo.

Única definición de accuracy del proyecto: runner, diff y reportes
importan de aquí (una fórmula, un solo sitio que mantener).
"""

from dataclasses import dataclass

from .models import CaseResult, Category, Difficulty


def accuracy(
    cases: list[CaseResult],
    category: Category | None = None,
    difficulty: Difficulty | None = None,
) -> float:
    relevant = [
        c
        for c in cases
        if (category is None or c.expected_category == category) and (difficulty is None or c.difficulty == difficulty)
    ]
    if not relevant:
        return 0.0
    return sum(1 for c in relevant if c.success) / len(relevant)


def avg_summary_score(cases: list[CaseResult]) -> float | None:
    scores = [c.summary_score for c in cases if c.summary_score is not None]
    if not scores:
        return None
    return sum(scores) / len(scores)


def avg_latency_ms(cases: list[CaseResult]) -> float | None:
    latencies = [c.latency_ms for c in cases if c.latency_ms is not None]
    if not latencies:
        return None
    return sum(latencies) / len(latencies)


def total_tokens(cases: list[CaseResult]) -> tuple[int, int]:
    """(input_tokens, output_tokens) totales del run."""
    return (
        sum(c.input_tokens or 0 for c in cases),
        sum(c.output_tokens or 0 for c in cases),
    )


@dataclass(frozen=True)
class DriftConfig:
    window: int
    threshold: float


def detect_drift(
    accuracies: list[float],
    window: int,
    threshold: float,
) -> tuple[bool, float | None]:
    """Deriva lenta: la media móvil de los últimos `window` runs cae bajo el umbral.

    Caza la degradación gradual que el diff run-a-run no ve: ningún salto
    individual dispara alerta, pero la tendencia baja. `accuracies` va en
    orden cronológico (el más viejo primero).

    Devuelve (hay_drift, media_movil) — media None si aún no hay ventana completa.
    """
    if len(accuracies) < window:
        return False, None
    moving_avg = sum(accuracies[-window:]) / window
    return moving_avg < threshold, moving_avg
