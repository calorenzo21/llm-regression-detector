"""The CLI's output layer, the only code that writes to stdout: each command's result as Rich text or as JSON.

Diagnostics are not output: they go to stderr through logging.
"""

import dataclasses
import json
import logging
from collections.abc import Callable, Sequence
from datetime import UTC
from enum import StrEnum
from typing import Any, Protocol

import typer
from rich import box
from rich.console import Console
from rich.table import Table
from rich.text import Text

from ..services import (
    BaselineComparison,
    CaseDiff,
    CaseOutcome,
    CaseProgress,
    DriftCheck,
    Footprint,
    FootprintDelta,
    GateStatus,
    PromotionDriftSummary,
    PromotionReason,
    PromotionRefusal,
    PromotionSummary,
    ProviderDriftSummary,
    RunDiff,
    RunRecord,
    RunSummary,
    SuiteEvaluationStart,
    SuiteGateObserver,
    SuiteGateSummary,
)

logger = logging.getLogger(__name__)

_STATUS_STYLE = {GateStatus.OK: "bold green", GateStatus.WARNING: "bold yellow", GateStatus.CRITICAL: "bold red"}


class OutputFormat(StrEnum):
    TEXT = "text"
    JSON = "json"


class Output(Protocol):
    """How a command shows its result, in one format."""

    def suite_gate_observer(self) -> SuiteGateObserver:
        """What follows a Suite's gate while it evaluates."""

    def suite_gate(self, summary: SuiteGateSummary) -> None:
        """Show what gating a Suite found, once it is done."""

    def promotion(self, summary: PromotionSummary) -> None:
        """Show what promote did with the Candidate run."""

    def history(self, runs: list[RunSummary]) -> None: ...

    def drift(self, check: DriftCheck) -> None: ...

    def provider_drift(self, summary: ProviderDriftSummary) -> None:
        """Show what checking a Suite for Provider drift found, once it is done."""

    def promotion_drift(self, summary: PromotionDriftSummary) -> None:
        """Show the trend of a Suite's Baselines, and whether it is Promotion drift."""

    def alert(self, text: str) -> None:
        """Show an alert that has no Slack webhook to go to."""

    def upgraded(self, revision: str) -> None: ...


def make_output(output_format: OutputFormat) -> Output:
    return JsonOutput() if output_format is OutputFormat.JSON else TextOutput()


class TextOutput:
    """For people: Rich on stdout."""

    def __init__(self) -> None:
        # Without markup or emoji codes, text such as a case id in brackets prints as it is.
        # Soft wrap keeps a long line whole where there is no terminal width, as in CI logs.
        self._console = Console(markup=False, emoji=False, highlight=False, soft_wrap=True)

    def suite_gate_observer(self) -> SuiteGateObserver:
        return _TextSuiteGateObserver(self._console)

    def suite_gate(self, summary: SuiteGateSummary) -> None:
        console, candidate, result = self._console, summary.candidate, summary.result
        console.print(Text.assemble(("Accuracy: ", "bold"), f"{candidate.accuracy:.2%}"))
        if candidate.judge_mean is not None:
            console.print(Text.assemble(("Judge mean: ", "bold"), f"{candidate.judge_mean:.2f}{_unscored(candidate.cases)}"))
        console.print()
        if summary.baseline is None or result.comparison is None:
            by_category = _table(["Category", "Cases", "Accuracy"], right_aligned=2)
            for category, score in candidate.categories.items():
                by_category.add_row(category, str(score.cases), f"{score.accuracy:.2%}")
            console.print(by_category)
            console.print()
            console.print(_footprint(candidate.footprint))
            console.print()
            _candidate_flaky_cases(console, [case for case in candidate.cases if case.flaky])
            _invalid_votes(console, candidate.cases)
        else:
            _suite_comparison(console, summary.baseline, candidate, result.comparison)
        if summary.promotion_required is not None:
            console.print(_promotion_required(summary), style="bold yellow")
            console.print()
        reports = (summary.reports.html, summary.reports.json, summary.reports.markdown)
        console.print(f"Reports: {', '.join(str(path) for path in reports if path)}")
        if summary.saved:
            console.print("Run saved to Run history.")

    def promotion(self, summary: PromotionSummary) -> None:
        run = summary.candidate
        if summary.refusal is not None:
            self._console.print(_promotion_refused(summary, summary.refusal), style="bold red")
            return
        judge_mean = f", Judge mean {run.judge_mean:.2f}" if run.judge_mean is not None else ""
        self._console.print(
            f"Promoted Run {str(run.run_id)[:8]} (accuracy {run.accuracy:.2%}{judge_mean}, Variant {run.variant.provider} "
            f"{run.variant.model} {run.variant.fingerprint[:12]}) to {summary.baseline_file}."
        )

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
                f"{run.accuracy:.2%}" + ("" if run.complete else "*"),
                f"{run.judge_mean:.2f}" if run.judge_mean is not None else "-",
                f"{run.avg_latency_ms:,.0f} ms" if run.avg_latency_ms is not None else "-",
            )
        self._console.print(table)
        if not all(run.complete for run in runs):
            self._console.print(
                "* Incomplete run: a provider failure stopped it, so its accuracy covers only the cases scored before."
            )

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

    def provider_drift(self, summary: ProviderDriftSummary) -> None:
        self.suite_gate(summary.gate)

    def promotion_drift(self, summary: PromotionDriftSummary) -> None:
        console, trend = self._console, summary.trend
        if trend.baselines:
            console.print(f"Baselines of Suite {summary.suite} in the history of {summary.baseline_file}, the oldest first")
            table = _table(["Promoted in commit", "On (UTC)", "Variant", "Accuracy", "Change"], right_aligned=2)
            previous: float | None = None
            for promoted in trend.baselines:
                baseline, variant = promoted.baseline, promoted.baseline.variant
                table.add_row(
                    promoted.commit[:12],
                    f"{promoted.committed_at.astimezone(UTC):%Y-%m-%d %H:%M}",
                    f"{variant.provider} {variant.model} {variant.fingerprint[:12]}",
                    f"{baseline.accuracy:.2%}",
                    f"{(baseline.accuracy - previous) * 100:+.2f} pts" if previous is not None else "",
                )
                previous = baseline.accuracy
            console.print(table)
            console.print()
        console.print(f"{trend.headline()}: {trend.describe()}.", style="bold yellow" if trend.detected else "")
        console.print()
        console.print(f"Report: {summary.report}")

    def alert(self, text: str) -> None:
        self._console.print(text, style="bold yellow")
        self._console.print()

    def upgraded(self, revision: str) -> None:
        self._console.print(f"Run history is at the latest migration, {revision}.")


class JsonOutput:
    """For scripts: one JSON document on stdout, and nothing else there."""

    def suite_gate_observer(self) -> SuiteGateObserver:
        return _LoggedSuiteGateObserver()

    def suite_gate(self, summary: SuiteGateSummary) -> None:
        _emit(summary.document())

    def promotion(self, summary: PromotionSummary) -> None:
        _emit(
            {
                "promoted": summary.promoted,
                "refusal": summary.refusal,
                "baseline_file": str(summary.baseline_file),
                "run": summary.candidate.model_dump(mode="json", exclude={"cases"}),
            }
        )

    def history(self, runs: list[RunSummary]) -> None:
        _emit({"runs": [run.model_dump(mode="json") for run in runs]})

    def drift(self, check: DriftCheck) -> None:
        _emit(dataclasses.asdict(check))

    def provider_drift(self, summary: ProviderDriftSummary) -> None:
        _emit({**summary.gate.document(), "alert": dataclasses.asdict(summary.alert) if summary.alert else None})

    def promotion_drift(self, summary: PromotionDriftSummary) -> None:
        _emit(summary.document())

    def alert(self, text: str) -> None:
        # stdout holds only the JSON
        logger.warning("%s", text)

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


def _repeats(count: int) -> str:
    """How many times a Run executes each case, in words."""
    return f"{count} repeat" if count == 1 else f"{count} repeats"


def _log_case(progress: CaseProgress) -> None:
    """The case's result for --verbose, a warning for each of its invalid votes, which says why it is one, and one when
    the Judge left it unscored, which says why."""
    for reason in progress.invalid_votes:
        logger.warning("Case %s voted for no category: %s", progress.case_id, reason)
    if progress.unscored is not None:
        logger.warning("The Judge left case %s unscored: %s", progress.case_id, progress.unscored)
    logger.info("Case %d/%d %s: %s", progress.index, progress.total, progress.case_id, "pass" if progress.success else "fail")


def _suite_comparison(console: Console, baseline: RunRecord, candidate: RunRecord, comparison: BaselineComparison) -> None:
    """The Candidate run against its Baseline: accuracy, each category with its cases, the flipped, Flaky and invalid-vote
    cases, and the signals."""
    diff, decision = comparison.diff, comparison.decision
    console.rule("Candidate run against its Baseline")
    console.print(
        f"Baseline: Run of {baseline.created_at:%Y-%m-%d %H:%M} UTC, commit {(baseline.source_commit or '-')[:12]}, "
        f"Variant {baseline.variant.provider} {baseline.variant.model} ({baseline.variant.fingerprint[:12]})"
    )
    console.print()
    console.print(
        f"Accuracy: {diff.baseline_accuracy:.2%} → {diff.candidate_accuracy:.2%} ({diff.global_delta * 100:+.2f} pts)",
        style=_trend(diff.global_delta),
    )
    judge_mean = _judge_mean_comparison(diff, candidate)
    if judge_mean is not None:
        console.print(judge_mean, style=_trend(diff.judge_mean_delta))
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

    console.print(_footprint_comparison(comparison.footprint))
    console.print()

    _flipped_cases(console, diff.regressions, diff.improvements)
    _flaky_cases(console, diff.flaky)
    _invalid_votes(console, candidate.cases)

    if decision.signals:
        console.print("Signals", style="bold")
        for signal in decision.signals:
            console.print(Text.assemble(f"  {signal.status.upper():<9}", signal.describe()))
        console.print()
    console.print(Text.assemble(("Gate status: ", "bold"), (decision.status.upper(), _STATUS_STYLE[decision.status])))
    console.print()


def _trend(delta: float | None) -> str:
    """Red for a score that dropped, green for one that rose."""
    if delta is None:
        return ""
    return "red" if delta < 0 else "green" if delta > 0 else ""


def _mean(value: float | None) -> str:
    return f"{value:.2f}" if value is not None else "unavailable"


def _unscored(cases: Sequence[CaseOutcome]) -> str:
    """How many of a judged Run's cases the Judge left unscored, when it left any."""
    unscored = sum(1 for case in cases if case.judge_score is None)
    return f", {unscored} of {len(cases)} cases unscored" if unscored else ""


def _judge_mean_comparison(diff: RunDiff, candidate: RunRecord) -> str | None:
    """The Judge mean in the Baseline and the Candidate run, and its delta; None when neither Run has one."""
    if diff.baseline_judge_mean is None and diff.candidate_judge_mean is None:
        return None
    line = f"Judge mean: {_mean(diff.baseline_judge_mean)} → {_mean(diff.candidate_judge_mean)}"
    if diff.judge_mean_delta is not None:
        line += f" ({diff.judge_mean_delta:+.2f})"
    return line + _unscored(candidate.cases)


def _milliseconds(value: float) -> str:
    return f"{value:,.0f} ms"


def _tokens(value: float) -> str:
    return f"{value:,.0f}"


def _usd(value: float) -> str:
    return f"${value:.4f}"


# Each Footprint figure, by its field: its label, and how to show a value of it
_FIGURES: tuple[tuple[str, str, Callable[[float], str]], ...] = (
    ("latency_p50_ms", "Latency p50", _milliseconds),
    ("latency_p95_ms", "Latency p95", _milliseconds),
    ("total_tokens", "Tokens", _tokens),
    ("estimated_cost_usd", "Estimated cost", _usd),
)


def _figure(value: float | None, unit: Callable[[float], str], signed: bool = False) -> str:
    """A Footprint figure in its unit, or "unavailable"; `signed` shows a delta's sign, + for none."""
    if value is None:
        return "unavailable"
    sign = "-" if value < 0 else "+" if signed else ""
    return sign + unit(abs(value))


def _footprint(footprint: Footprint) -> Table:
    """Each Footprint figure of a Candidate run that has no Baseline to compare with."""
    table = _table(["Footprint", "Candidate"], right_aligned=1)
    for name, label, unit in _FIGURES:
        table.add_row(label, _figure(getattr(footprint, name), unit))
    return table


def _footprint_comparison(footprint: FootprintDelta) -> Table:
    """Each Footprint figure of the Baseline and the Candidate run, and its delta."""
    table = _table(["Footprint", "Baseline", "Candidate", "Delta"], right_aligned=3)
    for name, label, unit in _FIGURES:
        figure = getattr(footprint, name)
        table.add_row(
            label, _figure(figure.baseline, unit), _figure(figure.candidate, unit), _figure(figure.delta, unit, signed=True)
        )
    return table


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
                _prediction(case.baseline),
                _prediction(case.candidate),
            )
        console.print(table)
    console.print()


def _flaky_cases(console: Console, cases: list[CaseDiff]) -> None:
    """Each case whose repeats disagree in either Run, with every vote in both: a row per Run keeps them narrow."""
    if not cases:
        console.print("Flaky cases: none")
        console.print()
        return
    console.print(f"Flaky cases ({len(cases)})", style="bold")
    table = _table(["Case", "Expected", "Run", "Votes"])
    for case in cases:
        table.add_row(case.candidate.case_id, case.candidate.expected_category, "Baseline", _votes(case.baseline))
        table.add_row("", "", "Candidate", _votes(case.candidate))
    console.print(table)
    console.print()


def _candidate_flaky_cases(console: Console, cases: list[CaseOutcome]) -> None:
    """Each case whose repeats disagree in a Candidate run that has no Baseline to compare with, with every vote."""
    if not cases:
        console.print("Flaky cases: none")
        console.print()
        return
    console.print(f"Flaky cases ({len(cases)})", style="bold")
    table = _table(["Case", "Expected", "Votes"])
    for case in cases:
        table.add_row(case.case_id, case.expected_category, _votes(case))
    console.print(table)
    console.print()


def _invalid_votes(console: Console, cases: Sequence[CaseOutcome]) -> None:
    """Each case of the Candidate run with a repeat that returned no valid category, with every vote."""
    invalid = [case for case in cases if case.invalid_votes]
    if not invalid:
        console.print("Cases with invalid votes: none")
        console.print()
        return
    console.print(f"Cases with invalid votes ({len(invalid)})", style="bold")
    table = _table(["Case", "Expected", "Votes"])
    for case in invalid:
        table.add_row(case.case_id, case.expected_category, _votes(case))
    console.print(table)
    console.print()


def _prediction(case: CaseOutcome) -> str:
    """The category a case predicted, or that its repeats reached none."""
    return case.predicted_category or "no majority"


def _votes(case: CaseOutcome) -> str:
    """Each repeat's vote, in the order the repeats ran."""
    return ", ".join(vote.category or "invalid" for vote in case.votes)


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


def _promotion_refused(summary: PromotionSummary, refusal: PromotionRefusal) -> str:
    """Why the Candidate run can't become the Baseline, in words."""
    match refusal:
        case PromotionRefusal.INCOMPLETE:
            why = (
                f"the Run is incomplete: a provider failure stopped it with {len(summary.candidate.cases)} cases scored, "
                "so no gate decided on it. Gate the Suite again and promote that Run."
            )
        case PromotionRefusal.STALE:
            why = (
                f"the Run is stale: the Suite version changed since it ran ({summary.candidate.suite.version[:12]} → "
                f"{summary.suite.version[:12]}), so its Golden dataset or Scorers differ. Gate the Suite again "
                "and promote that Run."
            )
        case PromotionRefusal.OTHER_VARIANT:
            run, declared = summary.candidate.variant, summary.variant
            why = (
                f"the Run evaluated another Variant than the one variant.yaml declares ({run.provider} {run.model} "
                f"{run.fingerprint[:12]}, not {declared.provider} {declared.model} {declared.fingerprint[:12]}), "
                "and the Baseline describes the declared one. Declare that Variant first, or gate the declared one "
                "and promote that Run."
            )
        case PromotionRefusal.CRITICAL:
            why = "the gate blocked the Run (Gate status critical), and Promotion never bypasses the gate."
    return f"Promotion refused: {why} {summary.baseline_file} is unchanged."


class _TextSuiteGateObserver:
    """Shows what a Suite's gate evaluates. Each case goes to the log, for --verbose."""

    def __init__(self, console: Console) -> None:
        self._console = console

    def evaluation_started(self, start: SuiteEvaluationStart) -> None:
        suite, variant, judge = start.suite, start.variant, start.judge
        self._console.print(
            f"Gating Suite {suite.name} (version {suite.version[:12]}): "
            f"{start.case_count} cases, {_repeats(start.repeats)} each, "
            f"Variant {variant.provider} {variant.model}, {variant.prompt_file} (fingerprint {variant.fingerprint[:12]})"
            + (f", Judge {judge.provider} {judge.model}" if judge is not None else "")
        )
        self._console.print()

    def case_evaluated(self, progress: CaseProgress) -> None:
        _log_case(progress)


class _LoggedSuiteGateObserver:
    """Follows a Suite's gate in the log alone, so stdout holds only the JSON."""

    def evaluation_started(self, start: SuiteEvaluationStart) -> None:
        logger.info(
            "Gating Suite %s: %d cases, %s each, Variant %s",
            start.suite.name,
            start.case_count,
            _repeats(start.repeats),
            start.variant.fingerprint[:12],
        )

    def case_evaluated(self, progress: CaseProgress) -> None:
        _log_case(progress)
