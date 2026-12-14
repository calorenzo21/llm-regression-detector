"""The CLI's output layer, the only code that writes to stdout: each command's result as Rich text or as JSON.

Diagnostics are not output: they go to stderr through logging.
"""

import dataclasses
import json
import logging
from collections.abc import Sequence
from enum import StrEnum
from typing import Any, Protocol

import typer
from rich import box
from rich.console import Console
from rich.table import Table
from rich.text import Text

from ..services import (
    CaseDiff,
    CaseProgress,
    Comparison,
    DriftCheck,
    EvaluationStart,
    GateDecision,
    GateObserver,
    GateOutcome,
    GateStatus,
    GateSummary,
    PromotionReason,
    RunDiff,
    RunMetrics,
    RunRecord,
    RunSummary,
    SuiteEvaluationStart,
    SuiteGateObserver,
    SuiteGateSummary,
    WrittenBaseline,
    describe_signal,
)

logger = logging.getLogger(__name__)

_STATUS_STYLE = {GateStatus.OK: "bold green", GateStatus.WARNING: "bold yellow", GateStatus.CRITICAL: "bold red"}


class OutputFormat(StrEnum):
    TEXT = "text"
    JSON = "json"


class Output(Protocol):
    """How a command shows its result, in one format."""

    def gate_observer(self, model: str | None, judge: bool) -> GateObserver:
        """What follows a gate while it runs. `model` and `judge` are what the command asked for."""

    def alert(self, text: str) -> None:
        """Show an alert that goes to the console, for want of a Slack webhook."""

    def gate(self, summary: GateSummary, slack_configured: bool) -> None:
        """Show what the gate did, once it is done."""

    def suite_gate_observer(self) -> SuiteGateObserver:
        """What follows a Suite's gate while it evaluates."""

    def suite_gate(self, summary: SuiteGateSummary) -> None:
        """Show what gating a Suite found, once it is done."""

    def history(self, runs: list[RunSummary]) -> None: ...

    def drift(self, check: DriftCheck) -> None: ...

    def written_baseline(self, written: WrittenBaseline | None) -> None: ...

    def upgraded(self, revision: str) -> None: ...


def make_output(output_format: OutputFormat) -> Output:
    return JsonOutput() if output_format is OutputFormat.JSON else TextOutput()


class TextOutput:
    """For people: Rich on stdout."""

    def __init__(self) -> None:
        # Without markup or emoji codes, text such as a case id in brackets prints as it is.
        # Soft wrap keeps a long line whole where there is no terminal width, as in CI logs.
        self._console = Console(markup=False, emoji=False, highlight=False, soft_wrap=True)

    def gate_observer(self, model: str | None, judge: bool) -> GateObserver:
        return _TextGateObserver(self._console, model, judge)

    def alert(self, text: str) -> None:
        self._console.print(text)

    def gate(self, summary: GateSummary, slack_configured: bool) -> None:
        # The observer showed the outcome; what is left came after it: the alert, the prompt check and the save
        if summary.alert is not None:
            if summary.alert.error is not None:
                self._console.print(f"Could not send the alert to Slack ({summary.alert.error})", style="yellow")
            elif slack_configured:
                self._console.print("Alert sent to Slack.")
        if summary.prompt_hash_conflict is not None:
            candidate = summary.outcome.candidate
            self._console.print(
                f"Prompt v{candidate.prompt_version} differs from the stored Runs of that version "
                f"({summary.prompt_hash_conflict[:12]} stored, {candidate.prompt_hash[:12]} now). "
                "Was it edited without a new version?",
                style="yellow",
            )
        if summary.saved:
            self._console.print("Run saved to Run history.")

    def suite_gate_observer(self) -> SuiteGateObserver:
        return _TextSuiteGateObserver(self._console)

    def suite_gate(self, summary: SuiteGateSummary) -> None:
        console, candidate, result = self._console, summary.candidate, summary.result
        console.print(Text.assemble(("Accuracy: ", "bold"), f"{candidate.accuracy:.2%}"))
        console.print()
        if summary.baseline is None or result.diff is None or result.decision is None:
            by_category = _table(["Category", "Cases", "Accuracy"], right_aligned=2)
            for category, score in candidate.categories.items():
                by_category.add_row(category, str(score.cases), f"{score.accuracy:.2%}")
            console.print(by_category)
            console.print()
        else:
            _suite_comparison(console, summary.baseline, result.diff, result.decision)
        if summary.promotion_required is not None:
            console.print(_promotion_required(summary), style="bold yellow")
            console.print()
        console.print(f"Reports: {', '.join(str(path) for path in (summary.reports.html, summary.reports.json) if path)}")
        if summary.saved:
            console.print("Run saved to Run history.")

    def history(self, runs: list[RunSummary]) -> None:
        if not runs:
            self._console.print("No stored Runs.")
            return
        table = _table(["Timestamp", "Model", "Prompt", "Accuracy", "Judge", "Mean latency"], right_aligned=3)
        for run in runs:
            table.add_row(
                f"{run.timestamp:%Y-%m-%d %H:%M}",
                run.model,
                f"v{run.prompt_version}",
                f"{run.accuracy:.2%}",
                f"{run.avg_summary_score:.2f}" if run.avg_summary_score is not None else "-",
                f"{run.avg_latency_ms:,.0f} ms" if run.avg_latency_ms is not None else "-",
            )
        self._console.print(table)

    def drift(self, check: DriftCheck) -> None:
        if check.moving_average is None:
            self._console.print(f"Drift needs {check.window} stored Runs; Run history has {check.runs_available}.")
        elif check.detected:
            self._console.print(_drift_detected(check), style="bold yellow")
        else:
            self._console.print(
                f"No drift: the moving average of the last {check.window} Runs is {check.moving_average:.2%}, "
                f"at or above the {check.threshold:.0%} threshold."
            )

    def written_baseline(self, written: WrittenBaseline | None) -> None:
        if written is None:
            self._console.print("No stored Runs to write as a Baseline.")
            return
        self._console.print(
            f"Wrote the latest stored Run ({str(written.run_id)[:8]}, accuracy {written.accuracy:.2%}) "
            f"to {written.path} as a Baseline."
        )

    def upgraded(self, revision: str) -> None:
        self._console.print(f"Run history is at the latest migration, {revision}.")


class JsonOutput:
    """For scripts: one JSON document on stdout, and nothing else there."""

    def gate_observer(self, model: str | None, judge: bool) -> GateObserver:
        return _LoggedGateObserver()

    def alert(self, text: str) -> None:
        # Still shown to whoever runs the command, but off stdout, which holds only the JSON
        typer.echo(text, err=True)

    def gate(self, summary: GateSummary, slack_configured: bool) -> None:
        _emit(_gate_document(summary, slack_configured))

    def suite_gate_observer(self) -> SuiteGateObserver:
        return _LoggedSuiteGateObserver()

    def suite_gate(self, summary: SuiteGateSummary) -> None:
        _emit(summary.document())

    def history(self, runs: list[RunSummary]) -> None:
        _emit({"runs": [run.model_dump(mode="json") for run in runs]})

    def drift(self, check: DriftCheck) -> None:
        _emit(dataclasses.asdict(check))

    def written_baseline(self, written: WrittenBaseline | None) -> None:
        baseline = None
        if written is not None:
            baseline = {"path": str(written.path), "run_id": str(written.run_id), "accuracy": written.accuracy}
        _emit({"baseline": baseline})

    def upgraded(self, revision: str) -> None:
        _emit({"revision": revision})


def _emit(document: dict[str, Any]) -> None:
    typer.echo(json.dumps(document, indent=2))


def _drift_detected(check: DriftCheck) -> str:
    return (
        f"Drift detected: the moving average of the last {check.window} Runs is {check.moving_average:.2%}, "
        f"below the {check.threshold:.0%} threshold."
    )


def _table(headers: Sequence[str], right_aligned: int = 0) -> Table:
    """A table without side borders, its last `right_aligned` columns, the numbers, aligned right."""
    table = Table(box=box.SIMPLE_HEAD, show_edge=False)
    for position, header in enumerate(headers):
        table.add_column(header, justify="right" if position >= len(headers) - right_aligned else "left")
    return table


class _TextGateObserver:
    """Shows a gate as it runs: what it evaluates, then the outcome. Each case goes to the log, for --verbose."""

    def __init__(self, console: Console, model: str | None, judge: bool) -> None:
        self._console = console
        self._model = model
        self._judge = judge

    def evaluation_started(self, start: EvaluationStart) -> None:
        self._console.print(
            f"Evaluating {start.case_count} cases: prompt v{start.prompt_version} ({start.prompt_hash[:12]}), "
            f"model {self._model or 'default'}, Judge {'on' if self._judge else 'off'}"
        )
        self._console.print()

    def case_evaluated(self, progress: CaseProgress) -> None:
        _log_case(progress)

    def outcome_ready(self, outcome: GateOutcome) -> None:
        self._metrics(outcome.metrics)
        if outcome.baseline is None:
            self._console.print("No stored Run to compare with yet.")
            return
        if outcome.comparison is None:
            self._console.print(
                f"The Golden dataset changed since the Baseline ({outcome.baseline.dataset_hash[:12]} → "
                f"{outcome.candidate.dataset_hash[:12]}), so the Runs can't be compared.",
                style="yellow",
            )
            return

        self._comparison(outcome.comparison)
        if outcome.drift is not None and outcome.drift.detected:
            self._console.print(_drift_detected(outcome.drift), style="bold yellow")
        if outcome.report_path is not None:
            self._console.print(f"Report: {outcome.report_path}")

    def _metrics(self, metrics: RunMetrics) -> None:
        self._console.print(Text.assemble(("Accuracy: ", "bold"), f"{metrics.accuracy:.2%}"))
        self._console.print()
        by_difficulty = _table(["Difficulty", "Accuracy"], right_aligned=1)
        for difficulty, difficulty_accuracy in metrics.accuracy_by_difficulty.items():
            by_difficulty.add_row(difficulty, f"{difficulty_accuracy:.2%}")
        by_category = _table(["Category", "Accuracy"], right_aligned=1)
        for category, category_accuracy in metrics.accuracy_by_category.items():
            by_category.add_row(category, f"{category_accuracy:.2%}")
        self._console.print(by_difficulty)
        self._console.print()
        self._console.print(by_category)
        self._console.print()

        if metrics.avg_summary_score is not None:
            self._console.print(f"Mean summary score (Judge, 1 to 5): {metrics.avg_summary_score:.2f}")
        if metrics.avg_latency_ms is not None:
            self._console.print(f"Mean latency per case: {metrics.avg_latency_ms:,.0f} ms")
            self._console.print(f"Tokens: {metrics.input_tokens:,} input / {metrics.output_tokens:,} output")
        self._console.print()

    def _comparison(self, comparison: Comparison) -> None:
        baseline, candidate, diff = comparison.baseline, comparison.candidate, comparison.diff

        self._console.rule("Candidate run against its Baseline")
        self._console.print(f"Model:          {baseline.model} → {candidate.model}")
        self._console.print(
            f"Prompt:         v{baseline.prompt_version} ({baseline.prompt_hash[:12]}) → "
            f"v{candidate.prompt_version} ({candidate.prompt_hash[:12]})"
        )
        self._console.print(f"Golden dataset: {candidate.dataset_hash[:12]} (unchanged)")
        self._console.print()

        trend = "red" if diff.global_delta < 0 else "green" if diff.global_delta > 0 else ""
        self._console.print(
            f"Accuracy: {comparison.baseline_accuracy:.2%} → {comparison.candidate_accuracy:.2%} "
            f"({diff.global_delta * 100:+.2f} pts)",
            style=trend,
        )
        if diff.summary_score_delta is not None:
            self._console.print(f"Mean summary score (Judge): {diff.summary_score_delta:+.2f} of 5")
        self._console.print()

        for title, cases in (("Regressions", diff.regressions), ("Improvements", diff.improvements)):
            if not cases:
                self._console.print(f"{title}: none")
                continue
            self._console.print(f"{title} ({len(cases)})", style="bold")
            table = _table(["Case", "Expected", "Baseline", "Candidate"])
            for case in cases:
                table.add_row(
                    case.candidate.case_id,
                    case.candidate.expected_category,
                    case.baseline.predicted_category,
                    case.candidate.predicted_category,
                )
            self._console.print(table)
        self._console.print()

        by_category = _table(["Category", "Accuracy delta"], right_aligned=1)
        for category, delta in diff.delta_per_category.items():
            by_category.add_row(category, f"{delta * 100:+.2f} pts")
        self._console.print(by_category)
        self._console.print()
        status = comparison.status
        self._console.print(Text.assemble(("Gate status: ", "bold"), (status.upper(), _STATUS_STYLE[status])))
        self._console.print()


class _LoggedGateObserver:
    """Follows a gate in the log alone, so stdout holds only the JSON that follows the gate."""

    def evaluation_started(self, start: EvaluationStart) -> None:
        logger.info("Evaluating %d cases: prompt v%d (%s)", start.case_count, start.prompt_version, start.prompt_hash[:12])

    def case_evaluated(self, progress: CaseProgress) -> None:
        _log_case(progress)

    def outcome_ready(self, outcome: GateOutcome) -> None:
        """The JSON shows the outcome once the gate is done."""


def _log_case(progress: CaseProgress) -> None:
    logger.info("Case %d/%d %s: %s", progress.index, progress.total, progress.case_id, "pass" if progress.success else "fail")


def _gate_document(summary: GateSummary, slack_configured: bool) -> dict[str, Any]:
    outcome = summary.outcome
    comparison = outcome.comparison
    alert = None
    if summary.alert is not None:
        alert = {
            "destination": "slack" if slack_configured else "console",
            "delivered": summary.alert.error is None,
            "error": summary.alert.error,
        }
    return {
        "status": summary.status,
        "candidate": outcome.candidate.model_dump(mode="json", exclude={"result_cases"}),
        "baseline": outcome.baseline.model_dump(mode="json", exclude={"result_cases"}) if outcome.baseline is not None else None,
        "metrics": dataclasses.asdict(outcome.metrics),
        "comparison": _comparison_document(comparison) if comparison is not None else None,
        "drift": dataclasses.asdict(outcome.drift) if outcome.drift is not None else None,
        "report_path": str(outcome.report_path) if outcome.report_path is not None else None,
        "alert": alert,
        "prompt_hash_conflict": summary.prompt_hash_conflict,
        "saved": summary.saved,
    }


def _comparison_document(comparison: Comparison) -> dict[str, Any]:
    diff = comparison.diff
    return {
        "baseline_accuracy": comparison.baseline_accuracy,
        "candidate_accuracy": comparison.candidate_accuracy,
        "accuracy_delta": diff.global_delta,
        "summary_score_delta": diff.summary_score_delta,
        "delta_per_category": diff.delta_per_category,
        "regressions": [_flipped_case_document(case) for case in diff.regressions],
        "improvements": [_flipped_case_document(case) for case in diff.improvements],
    }


def _flipped_case_document(case: CaseDiff) -> dict[str, str]:
    """A case that passes in one Run and fails in the other, with each Run's prediction."""
    return {
        "case_id": case.candidate.case_id,
        "expected": case.candidate.expected_category,
        "baseline": case.baseline.predicted_category,
        "candidate": case.candidate.predicted_category,
    }


def _suite_comparison(console: Console, baseline: RunRecord, diff: RunDiff, decision: GateDecision) -> None:
    """The Candidate run against its Baseline: accuracy, each category with its cases, the flipped cases and the signals."""
    console.rule("Candidate run against its Baseline")
    console.print(
        f"Baseline: Run of {baseline.created_at:%Y-%m-%d %H:%M} UTC, commit {(baseline.source_commit or '-')[:12]}, "
        f"Variant {baseline.variant.provider} {baseline.variant.model} ({baseline.variant.fingerprint[:12]})"
    )
    console.print()
    trend = "red" if diff.global_delta < 0 else "green" if diff.global_delta > 0 else ""
    console.print(
        f"Accuracy: {diff.baseline_accuracy:.2%} → {diff.candidate_accuracy:.2%} ({diff.global_delta * 100:+.2f} pts)",
        style=trend,
    )
    console.print()

    by_category = _table(["Category", "Cases", "Baseline", "Candidate", "Delta"], right_aligned=4)
    for category, scores in diff.categories.items():
        by_category.add_row(
            category,
            str(scores.cases),
            f"{scores.baseline_accuracy:.2%}",
            f"{scores.candidate_accuracy:.2%}",
            f"{scores.delta * 100:+.2f} pts",
        )
    console.print(by_category)
    console.print()

    _flipped_cases(console, diff.regressions, diff.improvements)

    if decision.signals:
        console.print("Signals", style="bold")
        for signal in decision.signals:
            console.print(Text.assemble(f"  {signal.status.upper():<9}", describe_signal(signal)))
        console.print()
    console.print(Text.assemble(("Gate status: ", "bold"), (decision.status.upper(), _STATUS_STYLE[decision.status])))
    console.print()


def _flipped_cases(console: Console, regressions: list[CaseDiff], improvements: list[CaseDiff]) -> None:
    for title, cases in (("Regressions", regressions), ("Improvements", improvements)):
        if not cases:
            console.print(f"{title}: none")
            continue
        console.print(f"{title} ({len(cases)})", style="bold")
        table = _table(["Case", "Expected", "Baseline", "Candidate"])
        for case in cases:
            table.add_row(
                case.candidate.case_id,
                case.candidate.expected_category,
                case.baseline.predicted_category,
                case.candidate.predicted_category,
            )
        console.print(table)
    console.print()


def _promotion_required(summary: SuiteGateSummary) -> str:
    """Why the Candidate run can't pass until a Promotion, in words."""
    candidate, baseline, path = summary.candidate, summary.baseline, summary.baseline_file
    match summary.promotion_required:
        case PromotionReason.NO_BASELINE:
            why = f"Suite {candidate.suite.name} has no Baseline yet ({path})."
        case PromotionReason.OUTDATED_BASELINE:
            why = f"{path} has a schema this version of the gate doesn't read."
        case PromotionReason.SUITE_CHANGED:
            versions = f"{baseline.suite.version[:12]} → " if baseline is not None else ""
            why = (
                f"the Baseline is not comparable: the Suite version changed since it ({versions}{candidate.suite.version[:12]}), "
                "so its Golden dataset or Scorers differ."
            )
        case PromotionReason.VARIANT_CHANGED:
            fingerprints = f"{baseline.variant.fingerprint[:12]} → " if baseline is not None else ""
            why = f"the Variant changed since the Baseline ({fingerprints}{candidate.variant.fingerprint[:12]})."
        case None:
            return ""
    return f"Promotion required: {why}"


class _TextSuiteGateObserver:
    """Shows what a Suite's gate evaluates. Each case goes to the log, for --verbose."""

    def __init__(self, console: Console) -> None:
        self._console = console

    def evaluation_started(self, start: SuiteEvaluationStart) -> None:
        suite, variant = start.suite, start.variant
        self._console.print(
            f"Gating Suite {suite.name} (version {suite.version[:12]}): {start.case_count} cases, "
            f"Variant {variant.provider} {variant.model}, {variant.prompt_file} (fingerprint {variant.fingerprint[:12]})"
        )
        self._console.print()

    def case_evaluated(self, progress: CaseProgress) -> None:
        _log_case(progress)


class _LoggedSuiteGateObserver:
    """Follows a Suite's gate in the log alone, so stdout holds only the JSON."""

    def evaluation_started(self, start: SuiteEvaluationStart) -> None:
        logger.info("Gating Suite %s: %d cases, Variant %s", start.suite.name, start.case_count, start.variant.fingerprint[:12])

    def case_evaluated(self, progress: CaseProgress) -> None:
        _log_case(progress)
