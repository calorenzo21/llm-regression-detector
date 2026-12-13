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
    """The Gate status of a diff.

    The rules, in order of precedence:
    1. CRITICAL when overall accuracy drops by `critical` or more.
    2. CRITICAL when one category drops by `category_critical` or more: a
       Category collapse, which a rise in overall accuracy can hide (one demo
       rose 2.5 points overall while general fell 40).
    3. WARNING when overall accuracy drops by `warning` or more.
    4. WARNING on any Regression, even when the net delta is positive (Churn).
    5. OK otherwise.
    """
    t = thresholds

    if diff.global_delta <= -t.critical:
        return GateStatus.CRITICAL
    if any(delta <= -t.category_critical for delta in diff.delta_per_category.values()):
        return GateStatus.CRITICAL
    if diff.global_delta <= -t.warning:
        return GateStatus.WARNING
    if diff.regressions:
        return GateStatus.WARNING
    return GateStatus.OK
