"""Gating a Candidate run against its Suite's Baseline: when the Runs compare, and when Promotion is required."""

import pytest

from regression_detector.domain.baseline_gate import OutdatedBaseline, PromotionReason, gate_against_baseline
from regression_detector.domain.models import Category, GateStatus
from regression_detector.domain.suite import Thresholds

B, T = Category.BILLING, Category.TECHNICAL
CATEGORIES = (B, T)
THRESHOLDS = Thresholds()
# Two cases per category: one Regression is -25 pts overall and -50 in its category
EXPECTED = {"b1": B, "b2": B, "t1": T, "t2": T}


@pytest.fixture
def record(record_factory):
    def make(failing: set[str] = frozenset(), suite_version: str = "suite-v1", fingerprint: str = "variant-a"):
        """Each case predicted right, but those in `failing`, which predict the other category."""
        outcomes = {
            case_id: (expected, expected if case_id not in failing else _other(expected))
            for case_id, expected in EXPECTED.items()
        }
        return record_factory(outcomes, suite_version=suite_version, fingerprint=fingerprint)

    return make


def _other(category: Category) -> Category:
    return T if category is B else B


def test_a_candidate_of_the_baselines_suite_and_variant_is_gated_without_promotion(record):
    result = gate_against_baseline(record(), record(failing={"t2"}), CATEGORIES, THRESHOLDS)

    assert result.comparison is not None
    assert result.comparison.decision.status is GateStatus.CRITICAL
    assert result.promotion_required is None


def test_without_a_baseline_promotion_is_required_and_nothing_is_compared(record):
    result = gate_against_baseline(None, record(), CATEGORIES, THRESHOLDS)

    assert result.promotion_required is PromotionReason.NO_BASELINE
    assert result.comparison is None


def test_a_baseline_of_an_outdated_schema_requires_promotion_and_nothing_is_compared(record):
    result = gate_against_baseline(OutdatedBaseline(schema_version=0), record(), CATEGORIES, THRESHOLDS)

    assert result.promotion_required is PromotionReason.OUTDATED_BASELINE
    assert result.comparison is None


def test_a_changed_suite_version_makes_the_baseline_not_comparable(record):
    result = gate_against_baseline(record(), record(suite_version="suite-v2"), CATEGORIES, THRESHOLDS)

    assert result.promotion_required is PromotionReason.SUITE_CHANGED
    assert result.comparison is None


def test_a_changed_variant_that_passes_requires_promotion_with_its_gate_status(record):
    baseline = record(failing={"b1"})
    result = gate_against_baseline(baseline, record(failing={"b1"}, fingerprint="variant-b"), CATEGORIES, THRESHOLDS)

    assert result.promotion_required is PromotionReason.VARIANT_CHANGED
    assert result.comparison is not None
    assert result.comparison.decision.status is GateStatus.OK


def test_a_changed_variant_that_is_critical_is_blocked_rather_than_promoted(record):
    result = gate_against_baseline(record(), record(failing={"b1"}, fingerprint="variant-b"), CATEGORIES, THRESHOLDS)

    assert result.comparison is not None
    assert result.comparison.decision.status is GateStatus.CRITICAL
    assert result.promotion_required is None


def test_the_comparison_covers_the_suites_categories_with_their_case_counts(record):
    result = gate_against_baseline(record(), record(failing={"b1"}), CATEGORIES, THRESHOLDS)

    assert result.comparison is not None
    assert list(result.comparison.diff.categories) == [B, T]
    assert result.comparison.diff.categories[B].cases == 2
    assert result.comparison.diff.categories[B].delta == -0.5


def test_a_record_derives_its_accuracy_and_per_category_scores_from_its_cases(record):
    record = record(failing={"b1"})

    assert record.accuracy == 0.75
    assert record.categories[B].model_dump() == {"cases": 2, "accuracy": 0.5}
    assert record.categories[T].model_dump() == {"cases": 2, "accuracy": 1.0}
