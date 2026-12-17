"""Promotion drift: a sustained decline across successive Baselines, each Promotion small enough to pass the gate.

The Baselines come from the git history of the Suite's Baseline file
(ADR-0002): each commit that changed it promoted one.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from .baseline_gate import OutdatedBaseline
from .gate import drop_in_points
from .records import RunRecord
from .suite import PromotionDriftPolicy


@dataclass(frozen=True)
class BaselineRevision:
    """A version of a Suite's Baseline file in its git history: the commit that wrote it, and the Baseline it holds."""

    commit: str
    committed_at: datetime
    # OutdatedBaseline for a schema this version of the gate doesn't read; None where the commit deleted the file
    baseline: RunRecord | OutdatedBaseline | None


class TrendStart(StrEnum):
    """Why the trend starts at its oldest Baseline."""

    # The trend spans the whole window
    WINDOW = "window"
    # The Suite had no Baseline before it
    FIRST_BASELINE = "first_baseline"
    # The Baseline before it measured another Suite version, whose accuracy doesn't compare
    SUITE_CHANGED = "suite_changed"
    # The Baseline before it has a schema this version of the gate doesn't read
    OUTDATED_BASELINE = "outdated_baseline"


@dataclass(frozen=True)
class PromotedBaseline:
    """A Baseline of the trend, and the commit that promoted it."""

    commit: str
    committed_at: datetime
    baseline: RunRecord


@dataclass(frozen=True)
class PromotionTrend:
    """The accuracy of a Suite's latest Baselines, the oldest first, and whether its fall is Promotion drift."""

    policy: PromotionDriftPolicy
    # At most the policy's window of them, all of one Suite version
    baselines: tuple[PromotedBaseline, ...]
    start: TrendStart

    @property
    def fall(self) -> float | None:
        """The points accuracy fell from the oldest Baseline to the newest, negative when it rose; None with fewer than
        two Baselines, which make no trend."""
        if len(self.baselines) < 2:
            return None
        # Plus 0.0, so a trend that held reads 0 rather than -0
        return drop_in_points(self.baselines[-1].baseline.accuracy - self.baselines[0].baseline.accuracy) + 0.0

    @property
    def detected(self) -> bool:
        return self.fall is not None and self.fall > self.policy.threshold

    def headline(self) -> str:
        """Whether the trend is Promotion drift, in a few words."""
        if self.fall is None:
            return "Too few Baselines for a trend"
        return "Promotion drift" if self.detected else "No Promotion drift"

    def describe(self) -> str:
        """What the headline rests on: how far accuracy fell across the trend, against the threshold, or why there are
        too few Baselines for a trend."""
        fall, threshold = self.fall, f"the {self.policy.threshold:g} pts threshold"
        if fall is None:
            return self._too_few()
        across = f"across the last {len(self.baselines)} Baselines"
        if self.detected:
            return f"accuracy fell {fall:.2f} pts {across}, past {threshold}"
        if fall > 0:
            return f"accuracy fell {fall:.2f} pts {across}, within {threshold}"
        # 0 minus, so a trend that held reads +0.00 rather than -0.00
        return f"accuracy did not fall {across} ({0 - fall:+.2f} pts), within {threshold}"

    def _too_few(self) -> str:
        """Why the trend has fewer than two Baselines."""
        if not self.baselines:
            if self.start is TrendStart.OUTDATED_BASELINE:
                return "the Suite's Baseline has a schema this version of the gate doesn't read"
            return "the Suite has no committed Baseline"
        match self.start:
            case TrendStart.SUITE_CHANGED:
                return "there is one, and the Baseline before it measured another Suite version"
            case TrendStart.OUTDATED_BASELINE:
                return "there is one, and the Baseline before it has a schema this version of the gate doesn't read"
            case _:
                return "there is one, the Suite's first"


def promotion_trend(revisions: Sequence[BaselineRevision], policy: PromotionDriftPolicy) -> PromotionTrend:
    """The trend of the latest Baselines in `revisions`, which lists the Baseline file's history newest first, as git
    does: all of it, or at least the policy's window of it.

    The trend spans the window, and stops short of it at the first Baseline
    that doesn't compare with the newest: one of another Suite version, whose
    accuracy measured something else, one of a schema this version of the
    gate doesn't read, or none.
    """
    newest_first: list[PromotedBaseline] = []
    for revision in revisions[: policy.window]:
        baseline = revision.baseline
        if baseline is None:
            start = TrendStart.FIRST_BASELINE
        elif isinstance(baseline, OutdatedBaseline):
            start = TrendStart.OUTDATED_BASELINE
        elif newest_first and baseline.suite.version != newest_first[0].baseline.suite.version:
            start = TrendStart.SUITE_CHANGED
        else:
            newest_first.append(PromotedBaseline(revision.commit, revision.committed_at, baseline))
            continue
        return PromotionTrend(policy=policy, baselines=tuple(reversed(newest_first)), start=start)
    start = TrendStart.WINDOW if len(newest_first) == policy.window else TrendStart.FIRST_BASELINE
    return PromotionTrend(policy=policy, baselines=tuple(reversed(newest_first)), start=start)
