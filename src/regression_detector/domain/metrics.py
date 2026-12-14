"""Measures over a Run's case results: accuracy, the Judge's mean score, latency and tokens.

Pure calculation, with no I/O and no LLM.

The project's only definition of accuracy: evaluation, the diff and the
reports all import it from here, so there is one formula to maintain.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from .models import CaseOutcome, CaseResult, Category, CategoryScore, Difficulty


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


def avg_summary_score(cases: list[CaseResult]) -> float | None:
    scores = [c.summary_score for c in cases if c.summary_score is not None]
    if not scores:
        return None
    return sum(scores) / len(scores)


def avg_latency_ms(cases: list[CaseResult]) -> float | None:
    latencies = [c.latency_ms for c in cases if c.latency_ms is not None]
    if not latencies:
        return None
    return sum(latencies) / len(latencies)


def total_tokens(cases: list[CaseResult]) -> tuple[int, int]:
    """The Run's total (input_tokens, output_tokens)."""
    return (
        sum(c.input_tokens or 0 for c in cases),
        sum(c.output_tokens or 0 for c in cases),
    )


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
