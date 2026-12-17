"""The JSON documents of a Suite's gate, the full typed outcome for scripts and for Promotion, and of the trend of its
Baselines."""

from typing import Any

from ..domain.baseline_gate import BaselineComparison, GateResult
from ..domain.models import CaseDiff, CaseOutcome
from ..domain.promotion_drift import PromotionTrend
from ..domain.records import GatedRun, RunRecord


def gate_document(candidate: RunRecord, baseline: RunRecord | None, result: GateResult) -> dict[str, Any]:
    """The Gate status and its signals, what Promotion requires, both Runs with their Footprints, their comparison, and
    the Candidate run's cases with invalid votes.

    The Gate status and the Candidate run are a GatedRun, the Run file promote
    reads back: the Candidate run is recorded whole, as a Baseline file would
    hold it. The Baseline is recorded without its cases, which its own file holds.
    """
    comparison = result.comparison
    gated = GatedRun(status=comparison.decision.status if comparison is not None else None, candidate=candidate)
    return {
        **gated.model_dump(mode="json"),
        "signals": [signal.model_dump(mode="json") for signal in comparison.decision.signals] if comparison is not None else [],
        "promotion_required": result.promotion_required,
        "baseline": baseline.model_dump(mode="json", exclude={"cases"}) if baseline is not None else None,
        "comparison": _comparison(comparison) if comparison is not None else None,
        "invalid_votes": [_invalid_votes(case) for case in candidate.cases if case.invalid_votes],
    }


def _comparison(comparison: BaselineComparison) -> dict[str, Any]:
    diff = comparison.diff
    return {
        "baseline_accuracy": diff.baseline_accuracy,
        "candidate_accuracy": diff.candidate_accuracy,
        "accuracy_delta": diff.global_delta,
        # Over the cases the Judge scored in each Run; None for a Run it scored none of, or a Suite without a Judge
        "baseline_judge_mean": diff.baseline_judge_mean,
        "candidate_judge_mean": diff.candidate_judge_mean,
        "judge_mean_delta": diff.judge_mean_delta,
        "categories": {
            category: {
                "cases": scores.cases,
                "baseline_accuracy": scores.baseline_accuracy,
                "candidate_accuracy": scores.candidate_accuracy,
                "delta": scores.delta,
            }
            for category, scores in diff.categories.items()
        },
        "regressions": [_flipped_case(case) for case in diff.regressions],
        "improvements": [_flipped_case(case) for case in diff.improvements],
        "flaky_cases": [_flaky_case(case) for case in diff.flaky],
        # Each figure in both Runs and its delta, None where either Run lacks it
        "footprint": comparison.footprint.model_dump(mode="json"),
    }


def _flipped_case(case: CaseDiff) -> dict[str, Any]:
    """A case that passes in one Run and fails in the other, with each Run's prediction, None where it had no majority,
    and whether it is a Flaky case in either Run."""
    return {
        "case_id": case.candidate.case_id,
        "expected": case.candidate.expected_category,
        "baseline": case.baseline.predicted_category,
        "candidate": case.candidate.predicted_category,
        "flaky": case.flaky,
    }


def _flaky_case(case: CaseDiff) -> dict[str, Any]:
    """A case whose repeats disagree in either Run, with each Run's votes in the order its repeats ran."""
    return {
        "case_id": case.candidate.case_id,
        "expected": case.candidate.expected_category,
        "baseline": [vote.category for vote in case.baseline.votes],
        "candidate": [vote.category for vote in case.candidate.votes],
    }


def _invalid_votes(case: CaseOutcome) -> dict[str, Any]:
    """A case of the Candidate run with a repeat that returned no valid category, with its votes in the order they ran."""
    return {
        "case_id": case.case_id,
        "expected": case.expected_category,
        "votes": [vote.category for vote in case.votes],
    }


def promotion_trend_document(trend: PromotionTrend) -> dict[str, Any]:
    """The trend of a Suite's Baselines: the policy it was measured against, each Baseline the oldest first with the
    commit that promoted it, why the trend starts where it does, and how far accuracy fell across it."""
    return {
        "window": trend.policy.window,
        "threshold": trend.policy.threshold,
        "baselines": [
            {
                "commit": promoted.commit,
                "committed_at": promoted.committed_at.isoformat(),
                **promoted.baseline.model_dump(mode="json", include={"run_id", "created_at", "variant", "accuracy"}),
            }
            for promoted in trend.baselines
        ],
        "start": trend.start,
        # In points; None with fewer than two Baselines, negative when accuracy rose
        "fall": trend.fall,
        "detected": trend.detected,
    }
