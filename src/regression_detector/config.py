"""Configuración por variables de entorno (12-factor) y política de umbrales.

Único punto del sistema que lee el entorno: el resto de módulos recibe
valores por parámetro, para seguir siendo testeable sin tocar os.environ.
"""
import os
from dataclasses import dataclass

from .models import RunDiff, RunStatus

DEFAULT_MODEL_ENV = "OLLAMA_MODEL"
DEFAULT_MODEL = "qwen2.5:7b"


def default_model() -> str:
    return os.environ.get(DEFAULT_MODEL_ENV, DEFAULT_MODEL)


def judge_model() -> str:
    return os.environ.get("JUDGE_MODEL", default_model())


def slack_webhook_url() -> str | None:
    return os.environ.get("SLACK_WEBHOOK_URL") or None


@dataclass(frozen=True)
class Thresholds:
    # Deltas en fracción (0.03 = 3 puntos porcentuales)
    warning: float = 0.03
    critical: float = 0.08
    # Caída de una sola categoría que se considera colapso aunque el global mejore
    category_critical: float = 0.25

    @classmethod
    def from_env(cls) -> "Thresholds":
        return cls(
            warning=float(os.environ.get("WARNING_THRESHOLD", cls.warning)),
            critical=float(os.environ.get("CRITICAL_THRESHOLD", cls.critical)),
            category_critical=float(
                os.environ.get("CATEGORY_CRITICAL_THRESHOLD", cls.category_critical)
            ),
        )


@dataclass(frozen=True)
class DriftConfig:
    window: int = 7
    threshold: float = 0.85

    @classmethod
    def from_env(cls) -> "DriftConfig":
        return cls(
            window=int(os.environ.get("DRIFT_WINDOW", cls.window)),
            threshold=float(os.environ.get("DRIFT_THRESHOLD", cls.threshold)),
        )


def classify_status(diff: RunDiff, thresholds: Thresholds | None = None) -> RunStatus:
    """Política de severidad de un diff.

    Reglas (en orden de prioridad):
    1. CRITICAL si el delta global cae más que `critical`.
    2. CRITICAL si UNA categoría cae más que `category_critical` — un delta
       global positivo puede esconder el colapso de una categoría entera
       (lección del demo A: +2.5 global con general en -40).
    3. WARNING si el delta global cae más que `warning`.
    4. WARNING si hay CUALQUIER regresión, aunque el neto sea positivo (churn).
    5. OK en el resto.
    """
    t = thresholds or Thresholds.from_env()

    if diff.global_delta <= -t.critical:
        return RunStatus.CRITICAL
    if any(delta <= -t.category_critical for delta in diff.delta_per_category.values()):
        return RunStatus.CRITICAL
    if diff.global_delta <= -t.warning:
        return RunStatus.WARNING
    if diff.regressions_list:
        return RunStatus.WARNING
    return RunStatus.OK
