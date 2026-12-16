"""Measures over a Run's case results: accuracy per category or difficulty, the Judge mean, the Footprint, and drift
across Runs.

Pure calculation, with no I/O and no LLM.

The project's only definition of accuracy: evaluation, the diff and the
reports all import it from here, so there is one formula to maintain.
"""

import math
from collections.abc import Sequence
from dataclasses import dataclass

from .models import CaseOutcome, Category, CategoryScore, Difficulty, Footprint, Price


def accuracy(
    cases: Sequence[CaseOutcome],
    category: Category | None = None,
    difficulty: Difficulty | None = None,
) -> float:
    relevant = [
        c
        for c in cases
        if (category is None or c.expected_category == category) and (difficulty is None or c.difficulty == difficulty)
    ]
    if not relevant:
        return 0.0
    return sum(1 for c in relevant if c.success) / len(relevant)


def category_scores(cases: Sequence[CaseOutcome], categories: Sequence[Category]) -> dict[Category, CategoryScore]:
    """Each of `categories`, in that order, with how many of `cases` expect it and their accuracy."""
    return {
        category: CategoryScore(
            cases=sum(1 for case in cases if case.expected_category == category),
            accuracy=accuracy(cases, category),
        )
        for category in categories
    }


def judge_mean(cases: Sequence[CaseOutcome]) -> float | None:
    """The mean of the Judge's scores over the cases it scored, or None when it scored none."""
    scores = [case.judge_score for case in cases if case.judge_score is not None]
    return sum(scores) / len(scores) if scores else None


def footprint(cases: Sequence[CaseOutcome], price: Price | None) -> Footprint:
    """The Footprint of `cases`' calls, one per vote, at the Variant's `price`.

    A figure is unavailable unless every call measured what it needs: a total
    of only some calls would understate it. The Estimated cost is also
    unavailable without a Price.
    """
    calls = [vote for case in cases for vote in case.votes]
    latencies = [call.latency_ms for call in calls if call.latency_ms is not None]
    measured_latency = bool(calls) and len(latencies) == len(calls)
    input_tokens = [call.input_tokens for call in calls if call.input_tokens is not None]
    output_tokens = [call.output_tokens for call in calls if call.output_tokens is not None]
    measured_tokens = bool(calls) and len(input_tokens) == len(output_tokens) == len(calls)

    cost = None
    if measured_tokens and price is not None:
        cost = (sum(input_tokens) * price.input_usd_per_mtok + sum(output_tokens) * price.output_usd_per_mtok) / 1_000_000
    return Footprint(
        latency_p50_ms=_percentile(latencies, 50) if measured_latency else None,
        latency_p95_ms=_percentile(latencies, 95) if measured_latency else None,
        total_tokens=sum(input_tokens) + sum(output_tokens) if measured_tokens else None,
        estimated_cost_usd=cost,
    )


def _percentile(values: Sequence[float], percent: float) -> float:
    """The `percent`-th percentile of `values`, interpolated linearly between the two closest ranks, as numpy does."""
    ordered = sorted(values)
    rank = (len(ordered) - 1) * percent / 100
    below = math.floor(rank)
    above = min(below + 1, len(ordered) - 1)
    return ordered[below] + (ordered[above] - ordered[below]) * (rank - below)


@dataclass(frozen=True)
class DriftConfig:
    window: int
    threshold: float


def detect_drift(
    accuracies: list[float],
    window: int,
    threshold: float,
) -> tuple[bool, float | None]:
    """Whether the moving average of the last `window` Runs' accuracy falls below `threshold`.

    It catches a gradual decline that no single gate sees: each Candidate run
    stays close enough to its Baseline to pass, but the trend goes down.
    `accuracies` is in chronological order, the oldest first.

    Returns (detected, moving_average); the average is None until there are
    `window` Runs.
    """
    if len(accuracies) < window:
        return False, None
    moving_avg = sum(accuracies[-window:]) / window
    return moving_avg < threshold, moving_avg
