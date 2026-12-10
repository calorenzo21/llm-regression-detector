"""The gate policy: the Gate status of a Candidate run's diff against its Baseline, given the thresholds."""

from dataclasses import dataclass

from .models import GateStatus, RunDiff


@dataclass(frozen=True)
class Thresholds:
    # Deltas as fractions (0.03 = 3 percentage points)
    warning: float
    critical: float
    # A single category's drop that counts as a collapse even when overall accuracy rises
    category_critical: float


def classify_status(diff: RunDiff, thresholds: Thresholds) -> GateStatus:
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
    t = thresholds

    if diff.global_delta <= -t.critical:
        return GateStatus.CRITICAL
    if any(delta <= -t.category_critical for delta in diff.delta_per_category.values()):
        return GateStatus.CRITICAL
    if diff.global_delta <= -t.warning:
        return GateStatus.WARNING
    if diff.regressions_list:
        return GateStatus.WARNING
    return GateStatus.OK
