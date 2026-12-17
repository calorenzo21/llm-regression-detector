"""What the use cases return: typed summaries that the CLI renders."""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..domain.baseline_gate import GateResult, PromotionReason
from ..domain.metrics import DriftConfig, detect_drift
from ..domain.models import GateStatus
from ..domain.promotion import PromotionRefusal
from ..domain.promotion_drift import PromotionTrend
from ..domain.records import RunRecord, SuiteRecord, VariantRecord
from ..domain.suite import JudgeScorer
from ..reporting.json_report import gate_document, promotion_trend_document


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
class CaseProgress:
    """The `index`-th of `total` cases, just scored, why each of its invalid votes is one, and why the Judge left it
    unscored."""

    index: int
    total: int
    case_id: str
    success: bool
    invalid_votes: tuple[str, ...] = ()
    # None when the Judge scored it, or the Suite has no Judge
    unscored: str | None = None


@dataclass(frozen=True)
class SuiteEvaluationStart:
    """The Suite and Variant a Candidate run is about to evaluate, how many times it runs each case, and the Judge that
    grades its summaries."""

    suite: SuiteRecord
    variant: VariantRecord
    case_count: int
    repeats: int
    # None for a Suite without a Judge
    judge: JudgeScorer | None = None


@dataclass(frozen=True)
class GateReports:
    """Where a gate wrote its reports."""

    json: Path
    # None when there was no Baseline to compare with
    html: Path | None
    # For the PR comment and the step summary
    markdown: Path


@dataclass(frozen=True)
class SuiteGateSummary:
    """Everything gating a Suite did: the Candidate run, its Baseline, the result, the reports and the record."""

    candidate: RunRecord
    # None when the Suite has no Baseline, or one of an outdated schema
    baseline: RunRecord | None
    baseline_file: Path
    result: GateResult
    reports: GateReports
    # Whether the Candidate run was stored in Run history
    saved: bool

    @property
    def status(self) -> GateStatus | None:
        """The Gate status, or None when there was nothing to compare with."""
        return self.result.comparison.decision.status if self.result.comparison is not None else None

    @property
    def promotion_required(self) -> PromotionReason | None:
        return self.result.promotion_required

    def document(self) -> dict[str, Any]:
        """The JSON report, and where the reports went and whether the Run was stored."""
        return {
            **gate_document(self.candidate, self.baseline, self.result),
            "reports": {
                "json": str(self.reports.json),
                "html": str(self.reports.html) if self.reports.html else None,
                "markdown": str(self.reports.markdown),
            },
            "saved": self.saved,
        }


@dataclass(frozen=True)
class PromotionSummary:
    """A Candidate run promoted to its Suite's Baseline, or why it was refused."""

    candidate: RunRecord
    # The Suite as it is now, which the Candidate run must still measure
    suite: SuiteRecord
    # The Variant the Suite declares, which the Candidate run must have evaluated
    variant: VariantRecord
    baseline_file: Path
    # None when the Run was promoted
    refusal: PromotionRefusal | None

    @property
    def promoted(self) -> bool:
        return self.refusal is None


@dataclass(frozen=True)
class Alert:
    """The alert a check for drift sent, as lines with Slack's *bold* markup, and why it wasn't delivered."""

    lines: tuple[str, ...]
    # None when it was delivered
    error: str | None = None


@dataclass(frozen=True)
class ProviderDriftSummary:
    """What a check for Provider drift found: the Run of the Baseline's Variant, gated against that Baseline, and the
    alert it sent."""

    gate: SuiteGateSummary
    # None when the Gate status is ok, so there was nothing to alert on
    alert: Alert | None


@dataclass(frozen=True)
class PromotionDriftSummary:
    """What a check for Promotion drift found: the trend of the Suite's Baselines in the history of its Baseline file,
    where its report went, and the alert it sent."""

    suite: str
    baseline_file: Path
    trend: PromotionTrend
    # The Markdown report, for the PR comment of a Promotion
    report: Path
    # None when the trend is no Promotion drift, so there was nothing to alert on
    alert: Alert | None

    def document(self) -> dict[str, Any]:
        """The trend as JSON, where its report went, and the alert."""
        return {
            "suite": self.suite,
            "baseline_file": str(self.baseline_file),
            **promotion_trend_document(self.trend),
            "report": str(self.report),
            "alert": dataclasses.asdict(self.alert) if self.alert is not None else None,
        }
