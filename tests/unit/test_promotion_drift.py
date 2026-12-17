"""Promotion drift: a sustained decline across successive Baselines, each Promotion small enough to pass the gate."""

from datetime import UTC, datetime, timedelta
from itertools import cycle, pairwise

import pytest

from conftest import make_record
from regression_detector.domain.baseline_gate import OutdatedBaseline, gate_against_baseline
from regression_detector.domain.models import Category, GateStatus
from regression_detector.domain.promotion_drift import BaselineRevision, TrendStart, promotion_trend
from regression_detector.domain.records import RunRecord
from regression_detector.domain.suite import PromotionDriftPolicy, Thresholds

# Ten cases per category: one case is 2.5 points overall and 10 in its category
CASES = 40


def _baseline(wrong: int, suite_version: str = "suite-version") -> RunRecord:
    """A Baseline of 40 cases, the categories in turn, whose first `wrong` cases fail."""
    expected = [category for category, _ in zip(cycle(Category), range(CASES), strict=False)]
    return make_record(
        {
            f"case-{number:02}": (category, Category.GENERAL if category is not Category.GENERAL else Category.BILLING)
            if number < wrong
            else (category, category)
            for number, category in enumerate(expected)
        },
        suite_version=suite_version,
    )


def _history(*baselines: RunRecord | OutdatedBaseline | None) -> list[BaselineRevision]:
    """`baselines`, the oldest first, as git lists their commits: the newest first. None is a commit that deleted the
    Baseline file."""
    first = datetime(2026, 12, 1, tzinfo=UTC)
    revisions = [
        BaselineRevision(commit=f"{number:040x}", committed_at=first + timedelta(days=number), baseline=baseline)
        for number, baseline in enumerate(baselines)
    ]
    return revisions[::-1]


def test_a_single_baseline_is_too_short_a_history_for_a_trend():
    trend = promotion_trend(_history(_baseline(wrong=0)), PromotionDriftPolicy())

    assert len(trend.baselines) == 1
    assert trend.fall is None
    assert not trend.detected


def test_a_suite_without_a_committed_baseline_has_no_trend():
    trend = promotion_trend([], PromotionDriftPolicy())

    assert trend.baselines == ()
    assert not trend.detected


def test_a_steady_series_is_no_promotion_drift():
    # Accuracy wavers a case either way from one Promotion to the next
    trend = promotion_trend(_history(*(_baseline(wrong) for wrong in (5, 6, 5, 4, 6, 5, 6))), PromotionDriftPolicy())

    assert [promoted.baseline.accuracy for promoted in trend.baselines] == [0.875, 0.85, 0.875, 0.9, 0.85, 0.875, 0.85]
    assert trend.fall == 2.5
    assert not trend.detected


def test_a_sustained_decline_whose_every_promotion_passed_the_gate_is_promotion_drift():
    # Each Promotion loses one more case, 2.5 points: one Regression, which only warns
    baselines = [_baseline(wrong) for wrong in range(7)]
    for before, after in pairwise(baselines):
        comparison = gate_against_baseline(before, after, tuple(Category), Thresholds()).comparison
        assert comparison is not None
        assert comparison.decision.status is GateStatus.WARNING

    trend = promotion_trend(_history(*baselines), PromotionDriftPolicy())

    # From 100% to 85% across the default window of 7 Baselines, past the default threshold of 8 points
    assert trend.fall == 15
    assert trend.detected


def test_a_rising_series_is_no_promotion_drift():
    trend = promotion_trend(_history(*(_baseline(wrong) for wrong in (6, 4, 2))), PromotionDriftPolicy())

    assert trend.fall == -10
    assert not trend.detected


def test_a_fall_of_exactly_the_threshold_is_not_yet_promotion_drift():
    falling = [_baseline(wrong) for wrong in range(5)]

    at_threshold = promotion_trend(_history(*falling[:4]), PromotionDriftPolicy(threshold=7.5))
    past_it = promotion_trend(_history(*falling), PromotionDriftPolicy(threshold=7.5))

    assert (at_threshold.fall, at_threshold.detected) == (7.5, False)
    assert (past_it.fall, past_it.detected) == (10, True)


def test_the_trend_spans_only_the_window():
    # Across all nine Baselines accuracy fell 10 points, but across the last seven only 5
    history = _history(*(_baseline(wrong) for wrong in (0, 1, 2, 3, 4, 4, 4, 4, 4)))

    trend = promotion_trend(history, PromotionDriftPolicy(window=7))

    assert [promoted.commit for promoted in trend.baselines] == [revision.commit for revision in reversed(history[:7])]
    assert trend.start is TrendStart.WINDOW
    assert trend.fall == 5
    assert not trend.detected


def test_a_history_shorter_than_the_window_starts_at_the_first_baseline():
    trend = promotion_trend(_history(*(_baseline(wrong) for wrong in (0, 2, 4))), PromotionDriftPolicy(window=7))

    assert len(trend.baselines) == 3
    assert trend.start is TrendStart.FIRST_BASELINE
    assert trend.fall == 10


@pytest.mark.parametrize(
    ("before", "start"),
    [
        (_baseline(wrong=0, suite_version="older-suite-version"), TrendStart.SUITE_CHANGED),
        (OutdatedBaseline(schema_version=1), TrendStart.OUTDATED_BASELINE),
        # A commit that deleted the Baseline file
        (None, TrendStart.FIRST_BASELINE),
    ],
    ids=["another Suite version", "outdated schema", "deleted"],
)
def test_the_trend_starts_after_the_last_baseline_that_does_not_compare(before, start):
    # Accuracy fell 15 points from the Baseline before, which the trend leaves out
    history = _history(_baseline(wrong=0), before, *(_baseline(wrong) for wrong in (4, 5, 6)))

    trend = promotion_trend(history, PromotionDriftPolicy())

    assert [promoted.baseline.accuracy for promoted in trend.baselines] == [0.9, 0.875, 0.85]
    assert trend.start is start
    assert trend.fall == 5
    assert not trend.detected
