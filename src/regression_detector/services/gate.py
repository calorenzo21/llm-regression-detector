"""Gate a Candidate run: evaluate a Variant, compare it with its Baseline, then report, alert and store it."""

import sqlite3
from dataclasses import dataclass
from typing import Protocol

from ..clients.llm import LLMClient
from ..clients.notifiers import Notifier
from ..domain.diff import diff_runs
from ..domain.gate import Thresholds, classify_status
from ..domain.metrics import DriftConfig, accuracy
from ..domain.models import EvalRun, GateStatus
from ..exceptions import NotificationError
from ..reporting.alert import build_alert_lines
from ..reporting.html import generate_html_report
from ..repositories import run_history
from ..repositories.baseline_file import read_baseline
from ..repositories.suite_files import load_dataset, load_prompt
from .evaluation import evaluate_variant
from .summaries import (
    AlertResult,
    CaseProgress,
    Comparison,
    DriftCheck,
    EvaluationStart,
    GateOutcome,
    GateSummary,
    RunMetrics,
)

# How many stored Runs the report's trend and the drift check look back over
TREND_LENGTH = 20


class GateObserver(Protocol):
    """Follows a gate while it runs, so its caller can show progress before the summary exists."""

    def evaluation_started(self, start: EvaluationStart) -> None: ...

    def case_evaluated(self, progress: CaseProgress) -> None: ...

    def outcome_ready(self, outcome: GateOutcome) -> None:
        """Called once the outcome is known, before any alert is sent or the Run is stored."""


@dataclass(frozen=True)
class GateRequest:
    prompt_path: str
    dataset_path: str
    write_report: bool = True
    # Alert even when the Gate status is ok
    alert_when_ok: bool = False


class Gate:
    """Gates Candidate runs of one LLM, graded by an optional Judge, under one set of thresholds."""

    def __init__(
        self,
        llm: LLMClient,
        judge: LLMClient | None,
        notifier: Notifier,
        thresholds: Thresholds,
        drift: DriftConfig,
    ) -> None:
        self._llm = llm
        self._judge = judge
        self._notifier = notifier
        self._thresholds = thresholds
        self._drift = drift

    async def against_baseline_file(self, path: str, request: GateRequest, observer: GateObserver) -> GateSummary:
        """Gate against the Baseline in the JSON file at `path`, as CI does. Nothing is stored."""
        baseline = read_baseline(path)
        outcome = await self._evaluate_and_compare(request, baseline, history=None, observer=observer)
        alert = await self._alert(outcome, request)
        return GateSummary(outcome, alert, prompt_hash_conflict=None, saved=False)

    async def against_last_stored_run(
        self,
        db_path: str,
        request: GateRequest,
        observer: GateObserver,
        save: bool = True,
    ) -> GateSummary:
        """Gate against the latest Run in the Run history at `db_path`, then store the Candidate run if `save`.

        This contradicts ADR-0002 and the glossary: Run history is never meant
        for gating, and the latest stored Run is no approved Baseline. It keeps
        the `run` command's behaviour until the gate moves to committed
        Baselines in M2.
        """
        history = run_history.connect(db_path)
        baseline = run_history.get_last_run(history)
        outcome = await self._evaluate_and_compare(request, baseline, history=history, observer=observer)
        alert = await self._alert(outcome, request)
        if not save:
            return GateSummary(outcome, alert, prompt_hash_conflict=None, saved=False)
        conflict = run_history.find_prompt_hash_conflict(history, outcome.candidate)
        run_history.save_run(outcome.candidate, history)
        return GateSummary(outcome, alert, prompt_hash_conflict=conflict, saved=True)

    async def _evaluate_and_compare(
        self,
        request: GateRequest,
        baseline: EvalRun | None,
        history: sqlite3.Connection | None,
        observer: GateObserver,
    ) -> GateOutcome:
        dataset = load_dataset(request.dataset_path)
        prompt = load_prompt(request.prompt_path)
        observer.evaluation_started(EvaluationStart(len(dataset.cases), prompt.version, prompt.hash))
        candidate = await evaluate_variant(prompt, dataset, self._llm, self._judge, on_case=observer.case_evaluated)

        comparison = drift = report_path = None
        # A changed Golden dataset leaves nothing to compare: its cases are not the Baseline's
        diff = diff_runs(baseline, candidate) if baseline is not None else None
        if baseline is not None and diff is not None:
            status = classify_status(diff, self._thresholds)
            comparison = Comparison(
                baseline=baseline,
                candidate=candidate,
                diff=diff,
                status=status,
                baseline_accuracy=accuracy(baseline.result_cases),
                candidate_accuracy=accuracy(candidate.result_cases),
            )
            trend = []
            if history is not None:
                trend = run_history.get_run_summaries(history, limit=TREND_LENGTH)
                drift = DriftCheck.of([run.accuracy for run in trend] + [accuracy(candidate.result_cases)], self._drift)
            if request.write_report:
                report_path = generate_html_report(
                    baseline,
                    candidate,
                    diff,
                    status,
                    trend,
                    (drift.detected, drift.moving_average) if drift is not None else (False, None),
                    dataset,
                )

        outcome = GateOutcome(
            candidate=candidate,
            metrics=RunMetrics.of(candidate.result_cases),
            baseline=baseline,
            comparison=comparison,
            drift=drift,
            report_path=report_path,
        )
        observer.outcome_ready(outcome)
        return outcome

    async def _alert(self, outcome: GateOutcome, request: GateRequest) -> AlertResult | None:
        comparison = outcome.comparison
        if comparison is None or (comparison.status is GateStatus.OK and not request.alert_when_ok):
            return None
        lines = build_alert_lines(
            comparison.status,
            comparison.diff,
            comparison.baseline,
            comparison.candidate,
            str(outcome.report_path) if outcome.report_path is not None else None,
        )
        try:
            await self._notifier.send(lines)
        except NotificationError as error:
            return AlertResult(error=str(error))
        return AlertResult()
