"""What the use cases return: typed summaries that the CLI renders."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

from ..domain.metrics import DriftConfig, accuracy, avg_latency_ms, avg_summary_score, detect_drift, total_tokens
from ..domain.models import CaseResult, Category, Difficulty, EvalRun, GateStatus, RunDiff


@dataclass(frozen=True)
class RunMetrics:
    """A Run's scores: overall, per difficulty, per category, and its cost in time and tokens."""

    accuracy: float
    accuracy_by_difficulty: dict[Difficulty, float]
    accuracy_by_category: dict[Category, float]
    avg_summary_score: float | None
    avg_latency_ms: float | None
    input_tokens: int
    output_tokens: int

    @classmethod
    def of(cls, cases: list[CaseResult]) -> RunMetrics:
        input_tokens, output_tokens = total_tokens(cases)
        return cls(
            accuracy=accuracy(cases),
            accuracy_by_difficulty={difficulty: accuracy(cases, difficulty=difficulty) for difficulty in Difficulty},
            accuracy_by_category={category: accuracy(cases, category=category) for category in Category},
            avg_summary_score=avg_summary_score(cases),
            avg_latency_ms=avg_latency_ms(cases),
            input_tokens=input_tokens,
            output_tokens=output_tokens,
        )


@dataclass(frozen=True)
class DriftCheck:
    """Whether the moving average of the last `window` Runs fell below `threshold`."""

    window: int
    threshold: float
    runs_available: int
    # None until there are `window` Runs to average
    moving_average: float | None
    detected: bool

    @classmethod
    def of(cls, accuracies: list[float], config: DriftConfig) -> DriftCheck:
        """`accuracies` in chronological order, the oldest first."""
        detected, moving_average = detect_drift(accuracies, config.window, config.threshold)
        return cls(config.window, config.threshold, len(accuracies), moving_average, detected)


@dataclass(frozen=True)
class EvaluationStart:
    """What a Run is about to evaluate."""

    case_count: int
    prompt_version: int
    prompt_hash: str


@dataclass(frozen=True)
class CaseProgress:
    """The `index`-th of `total` cases, just scored."""

    index: int
    total: int
    case_id: str
    success: bool


@dataclass(frozen=True)
class Comparison:
    """A Candidate run compared case by case with its Baseline, and the Gate status that follows."""

    baseline: EvalRun
    candidate: EvalRun
    diff: RunDiff
    status: GateStatus
    baseline_accuracy: float
    candidate_accuracy: float


@dataclass(frozen=True)
class GateOutcome:
    """A Candidate run and how it compares with its Baseline, before any alert is sent or the Run is stored."""

    candidate: EvalRun
    metrics: RunMetrics
    # None when there is no Run to compare with
    baseline: EvalRun | None
    # None without a Baseline, or when the Golden dataset changed since the Baseline
    comparison: Comparison | None
    # Only when gating against Run history, which holds the trend
    drift: DriftCheck | None
    report_path: Path | None


@dataclass(frozen=True)
class AlertResult:
    """An alert that was handed to the notifier, and why delivery failed if it did."""

    error: str | None = None


@dataclass(frozen=True)
class GateSummary:
    """Everything a gate did: the outcome, the alert, the prompt check and whether the Run was stored."""

    outcome: GateOutcome
    # None when no alert was due
    alert: AlertResult | None
    # The content hash of a stored Run with the same prompt version but other content
    prompt_hash_conflict: str | None
    saved: bool

    @property
    def status(self) -> GateStatus | None:
        """The Gate status, or None when there was nothing to compare with."""
        return self.outcome.comparison.status if self.outcome.comparison is not None else None


@dataclass(frozen=True)
class WrittenBaseline:
    """The latest stored Run, written to `path` as a Baseline file."""

    path: Path
    run_id: UUID
    accuracy: float
