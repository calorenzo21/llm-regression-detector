"""Gating a Candidate run against its Suite's Baseline: when the Runs compare, and when Promotion is required."""

import pytest

from regression_detector.domain.baseline_gate import OutdatedBaseline, PromotionReason, gate_against_baseline
from regression_detector.domain.models import CallStats, Category, GateStatus, Price
from regression_detector.domain.suite import Thresholds

B, T = Category.BILLING, Category.TECHNICAL
CATEGORIES = (B, T)
THRESHOLDS = Thresholds()
# Two cases per category: one Regression is -25 pts overall and -50 in its category
EXPECTED = {"b1": B, "b2": B, "t1": T, "t2": T}
PRICE = Price(input_usd_per_mtok=1, output_usd_per_mtok=5)


@pytest.fixture
def record(record_factory):
    def make(
        failing: set[str] = frozenset(),
        suite_version: str = "suite-v1",
        fingerprint: str = "variant-a",
        call: CallStats | None = None,
    ):
        """Each case predicted right, but those in `failing`, which predict the other category.

        Every case's call measured `call`; without it, the cases measured nothing.
        """
        outcomes = {
            case_id: (expected, expected if case_id not in failing else _other(expected))
            for case_id, expected in EXPECTED.items()
        }
        calls = [call] * len(outcomes) if call is not None else None
        return record_factory(outcomes, suite_version=suite_version, fingerprint=fingerprint, calls=calls, price=PRICE)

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


# --- the Footprint -----------------------------------------------------------

BASELINE_CALL = CallStats(latency_ms=100, input_tokens=100, output_tokens=10)


@pytest.mark.parametrize("failing", [frozenset(), {"b1"}], ids=["ok", "critical"])
def test_the_footprint_never_changes_the_gate_status(record, failing):
    baseline = record(call=BASELINE_CALL)
    slower_and_costlier = CallStats(latency_ms=9_000, input_tokens=50_000, output_tokens=5_000)
    faster_and_cheaper = CallStats(latency_ms=1, input_tokens=1, output_tokens=1)

    decisions = [
        gate_against_baseline(baseline, record(failing=failing, call=call), CATEGORIES, THRESHOLDS).comparison.decision
        for call in (BASELINE_CALL, slower_and_costlier, faster_and_cheaper, None)
    ]

    assert decisions[1] == decisions[2] == decisions[3] == decisions[0]


def test_the_comparison_reports_each_footprint_figure_against_the_baseline(record):
    candidate = record(call=CallStats(latency_ms=250, input_tokens=300, output_tokens=20))

    footprint = gate_against_baseline(record(call=BASELINE_CALL), candidate, CATEGORIES, THRESHOLDS).comparison.footprint

    assert footprint.latency_p95_ms.model_dump() == {"baseline": 100, "candidate": 250, "delta": 150}
    # Four calls each: 440 tokens in the Baseline, 1,280 in the Candidate run
    assert footprint.total_tokens.model_dump() == {"baseline": 440, "candidate": 1280, "delta": 840}
    # $0.0006 for the Baseline's 400 input and 40 output tokens, $0.0016 for the Candidate run's 1,200 and 80
    assert footprint.estimated_cost_usd.delta == pytest.approx(0.001)


def test_a_baseline_without_a_footprint_leaves_every_delta_unavailable(record):
    candidate = record(call=CallStats(latency_ms=250, input_tokens=300, output_tokens=20))

    footprint = gate_against_baseline(record(), candidate, CATEGORIES, THRESHOLDS).comparison.footprint

    assert footprint.latency_p50_ms.model_dump() == {"baseline": None, "candidate": 250, "delta": None}
    assert {name: figure.delta for name, figure in footprint} == dict.fromkeys(
        ["latency_p50_ms", "latency_p95_ms", "total_tokens", "estimated_cost_usd"]
    )
