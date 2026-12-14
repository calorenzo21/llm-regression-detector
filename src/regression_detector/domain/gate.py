"""The gate policy: the Gate status of a Candidate run's diff against its Baseline, given the thresholds."""

from enum import StrEnum

from pydantic import BaseModel, ConfigDict

from .models import Category, GateStatus, RunDiff
from .suite import Thresholds


def drop_in_points(delta: float) -> float:
    """A delta in accuracy (-0.05) as the points it dropped (5.0), rounded so that 9/12 - 12/12 drops exactly 25.

    Without the rounding, float noise would decide whether a drop of exactly a threshold exceeds it.
    """
    return round(-delta * 100, 6)


class Signal(StrEnum):
    """A rule of the gate policy that can raise the Gate status."""

    # Overall accuracy dropped by more than the warning or the critical threshold
    OVERALL_DROP = "overall_drop"
    # One category dropped by more than the Category collapse threshold
    CATEGORY_COLLAPSE = "category_collapse"
    # A case that passed in the Baseline fails in the Candidate run
    REGRESSIONS = "regressions"


class TriggeredSignal(BaseModel):
    """A signal the diff triggered, the Gate status it raises, and the value that triggered it."""

    model_config = ConfigDict(frozen=True)

    signal: Signal
    status: GateStatus
    # The points dropped, or the number of Regressions
    value: float
    # The threshold the drop exceeded, in points; None for Regressions, where any one counts
    threshold: float | None
    # The category that collapsed
    category: Category | None = None

    def describe(self) -> str:
        """The signal in words, with its value and the threshold it exceeded."""
        match self.signal:
            case Signal.OVERALL_DROP:
                return f"Overall accuracy dropped {self.value:.2f} pts ({self.status} above {self.threshold:g} pts)"
            case Signal.CATEGORY_COLLAPSE:
                return (
                    f"Category collapse in {self.category}: dropped {self.value:.2f} pts "
                    f"({self.status} above {self.threshold:g} pts)"
                )
            case Signal.REGRESSIONS:
                count = int(self.value)
                return f"{count} Regression{'s' if count != 1 else ''} ({self.status} at any)"


class GateDecision(BaseModel):
    """The Gate status of a diff, and every signal behind it."""

    model_config = ConfigDict(frozen=True)

    status: GateStatus
    signals: tuple[TriggeredSignal, ...]


def decide(diff: RunDiff, thresholds: Thresholds) -> GateDecision:
    """The Gate status of a diff: the highest status any signal raises, or OK when none triggers.

    - Overall accuracy dropping by more than `critical` points is CRITICAL, and by more than `warning` points, WARNING.
    - One category dropping by more than `category_collapse` points is CRITICAL: a Category collapse,
      which a rise in overall accuracy can hide (one demo rose 2.5 points overall while general fell 40).
    - Any Regression is WARNING, even when the net delta is positive (Churn).
    """
    t = thresholds
    signals: list[TriggeredSignal] = []

    overall_drop = drop_in_points(diff.global_delta)
    if overall_drop > t.critical:
        signals.append(
            TriggeredSignal(signal=Signal.OVERALL_DROP, status=GateStatus.CRITICAL, value=overall_drop, threshold=t.critical)
        )
    elif overall_drop > t.warning:
        signals.append(
            TriggeredSignal(signal=Signal.OVERALL_DROP, status=GateStatus.WARNING, value=overall_drop, threshold=t.warning)
        )

    for category, delta in diff.delta_per_category.items():
        category_drop = drop_in_points(delta)
        if category_drop > t.category_collapse:
            signals.append(
                TriggeredSignal(
                    signal=Signal.CATEGORY_COLLAPSE,
                    status=GateStatus.CRITICAL,
                    value=category_drop,
                    threshold=t.category_collapse,
                    category=category,
                )
            )

    if diff.regressions:
        signals.append(
            TriggeredSignal(signal=Signal.REGRESSIONS, status=GateStatus.WARNING, value=len(diff.regressions), threshold=None)
        )

    return GateDecision(
        status=max((s.status for s in signals), key=_STATUS_ORDER.index, default=GateStatus.OK), signals=tuple(signals)
    )


# The Gate statuses in the order they rise
_STATUS_ORDER = [GateStatus.OK, GateStatus.WARNING, GateStatus.CRITICAL]
