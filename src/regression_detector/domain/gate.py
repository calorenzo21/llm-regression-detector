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
    # Whether only Regressions on Flaky cases took the drop past its critical threshold, so it warns instead
    flaky: bool = False

    def describe(self) -> str:
        """The signal in words, with its value and the threshold it exceeded."""
        match self.signal:
            case Signal.OVERALL_DROP:
                return f"Overall accuracy dropped {self.value:.2f} pts ({self._exceeded()})"
            case Signal.CATEGORY_COLLAPSE:
                return f"Category collapse in {self.category}: dropped {self.value:.2f} pts ({self._exceeded()})"
            case Signal.REGRESSIONS:
                count = int(self.value)
                return f"{count} Regression{'s' if count != 1 else ''} ({self.status} at any)"

    def _exceeded(self) -> str:
        """The threshold a drop exceeded, and why it only warns when Flaky cases took it there."""
        if self.flaky:
            return f"critical above {self.threshold:g} pts, but only through Flaky cases, which never block"
        return f"{self.status} above {self.threshold:g} pts"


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
    - A drop that its Regressions on Flaky cases alone take past its critical threshold is WARNING instead,
      marked flaky: a Flaky case can't block a merge (ADR-0003). Its Regressions still warn.
    """
    t = thresholds
    signals: list[TriggeredSignal] = []
    flaky = [case for case in diff.regressions if case.flaky]

    overall_drop = drop_in_points(diff.global_delta)
    if overall_drop > t.critical:
        steady = drop_in_points(diff.global_delta + len(flaky) / diff.cases) > t.critical
        signals.append(
            TriggeredSignal(
                signal=Signal.OVERALL_DROP,
                status=GateStatus.CRITICAL if steady else GateStatus.WARNING,
                value=overall_drop,
                threshold=t.critical,
                flaky=not steady,
            )
        )
    elif overall_drop > t.warning:
        signals.append(
            TriggeredSignal(signal=Signal.OVERALL_DROP, status=GateStatus.WARNING, value=overall_drop, threshold=t.warning)
        )

    for category, scores in diff.categories.items():
        category_drop = drop_in_points(scores.delta)
        if category_drop > t.category_collapse:
            flaky_here = sum(1 for case in flaky if case.candidate.expected_category == category)
            steady = drop_in_points(scores.delta + flaky_here / scores.cases) > t.category_collapse
            signals.append(
                TriggeredSignal(
                    signal=Signal.CATEGORY_COLLAPSE,
                    status=GateStatus.CRITICAL if steady else GateStatus.WARNING,
                    value=category_drop,
                    threshold=t.category_collapse,
                    category=category,
                    flaky=not steady,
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
