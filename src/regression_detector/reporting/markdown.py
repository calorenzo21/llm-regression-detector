"""The Markdown report of a Suite's gate, which CI posts verbatim as the PR comment and the job's step summary."""

from ..domain.baseline_gate import GateResult
from ..domain.gate import TriggeredSignal
from ..domain.models import CaseDiff, CaseOutcome, FigureDelta, FootprintDelta, GateStatus, RunDiff
from ..domain.records import RunRecord
from .figures import FIGURES, figure, mean

_STATUS = {GateStatus.OK: "✅ **OK**", GateStatus.WARNING: "⚠️ **WARNING**", GateStatus.CRITICAL: "🚨 **CRITICAL**"}


def render_gate_markdown(candidate: RunRecord, baseline: RunRecord | None, result: GateResult) -> str:
    """The report of a Candidate run against its Baseline: the Gate status and the signals behind it, each category's
    accuracy, the Judge mean, both Footprints, and every case that flipped or is a Flaky case."""
    sections = [f"## Regression gate: {candidate.suite.name}"]
    comparison = result.comparison
    if comparison is not None:
        diff = comparison.diff
        sections.append(_gate_status(comparison.decision.status, comparison.decision.signals))
        sections.append(_accuracy(diff))
        if diff.baseline_judge_mean is not None or diff.candidate_judge_mean is not None:
            sections.append(_judge_mean(diff, candidate))
        sections.append(_footprint(comparison.footprint))
        sections.append(_flipped("Regressions", diff.regressions))
        sections.append(_flipped("Improvements", diff.improvements))
        sections.append(_flaky(diff.flaky))
    return "\n\n".join(sections) + "\n"


def _gate_status(status: GateStatus, signals: tuple[TriggeredSignal, ...]) -> str:
    """The Gate status, and each signal that raised it with the value that triggered it."""
    listed = "\n".join(f"- **{signal.status.upper()}** {signal.describe()}" for signal in signals)
    return (
        f"### Gate status\n\n{_STATUS[status]}\n\n{listed or 'No signal: the Candidate run matches its Baseline case by case.'}"
    )


def _accuracy(diff: RunDiff) -> str:
    """Overall and each category's accuracy in both Runs, with how many cases each holds."""
    rows = [_score_row("**Overall**", diff.cases, diff.baseline_accuracy, diff.candidate_accuracy)]
    rows += [
        _score_row(category, scores.cases, scores.baseline_accuracy, scores.candidate_accuracy)
        for category, scores in diff.categories.items()
    ]
    return _table("### Accuracy by category", ["", "Cases", "Baseline", "Candidate", "Δ"], rows, numeric_from=1)


def _score_row(label: str, cases: int, baseline_accuracy: float, candidate_accuracy: float) -> str:
    delta = candidate_accuracy - baseline_accuracy
    return f"| {label} | {cases} | {baseline_accuracy:.2%} | {candidate_accuracy:.2%} | {delta * 100:+.2f} pts |"


def _judge_mean(diff: RunDiff, candidate: RunRecord) -> str:
    """The Judge mean in both Runs and its delta on the 1-5 scale, with how many cases the Judge scored in the Candidate
    run."""
    scored = sum(1 for case in candidate.cases if case.judge_score is not None)
    delta = f"{diff.judge_mean_delta:+.2f}" if diff.judge_mean_delta is not None else "unavailable"
    return _table(
        "### Judge mean",
        ["Baseline", "Candidate", "Δ"],
        [f"| {mean(diff.baseline_judge_mean)} | {mean(diff.candidate_judge_mean)} | {delta} |"],
        numeric_from=0,
        note=f"The Judge's 1-5 grade of each summary, over the {scored} of {len(candidate.cases)} cases it scored in the "
        "Candidate run.",
    )


def _footprint(footprint: FootprintDelta) -> str:
    """Each Footprint figure of the Baseline and the Candidate run, and its delta."""
    rows = []
    for name, label, unit in FIGURES:
        value: FigureDelta = getattr(footprint, name)
        rows.append(
            f"| {label} | {figure(value.baseline, unit)} | {figure(value.candidate, unit)} | "
            f"{figure(value.delta, unit, signed=True)} |"
        )
    return _table(
        "### Footprint",
        ["", "Baseline", "Candidate", "Δ"],
        rows,
        numeric_from=1,
        note="Latency, tokens and Estimated cost, against the Baseline's. They never change the Gate status.",
    )


def _flipped(title: str, cases: list[CaseDiff]) -> str:
    """Each case that passes in one Run and fails in the other, with each Run's prediction."""
    rows = [
        f"| `{case.candidate.case_id}` | {case.candidate.expected_category} | {_prediction(case.baseline)} | "
        f"{_prediction(case.candidate)}{' (flaky)' if case.flaky else ''} |"
        for case in cases
    ]
    return _table(f"### {title} ({len(cases)})", ["Case", "Expected", "Baseline", "Candidate"], rows)


def _flaky(cases: list[CaseDiff]) -> str:
    """Each case whose repeats disagree in either Run, with every vote in both."""
    rows = [
        f"| `{case.candidate.case_id}` | {case.candidate.expected_category} | {_votes(case.baseline)} | "
        f"{_votes(case.candidate)} |"
        for case in cases
    ]
    return _table(
        f"### Flaky cases ({len(cases)})",
        ["Case", "Expected", "Baseline votes", "Candidate votes"],
        rows,
        note="Cases whose repeats disagreed in either Run. A Regression on one warns, but never blocks.",
    )


def _prediction(case: CaseOutcome) -> str:
    """The category a case predicted, or that its repeats reached none."""
    return case.predicted_category or "no majority"


def _votes(case: CaseOutcome) -> str:
    """Each repeat's vote, in the order the repeats ran."""
    return ", ".join(vote.category or "invalid" for vote in case.votes)


def _table(heading: str, headers: list[str], rows: list[str], numeric_from: int | None = None, note: str = "") -> str:
    """A section of `heading`, an optional `note`, and a table of `rows`, or "None." without rows. The columns from
    `numeric_from` on hold numbers, aligned right."""
    if not rows:
        return f"{heading}\n\nNone."
    alignments = ["--:" if numeric_from is not None and position >= numeric_from else "---" for position in range(len(headers))]
    lines = [heading, ""]
    if note:
        lines += [note, ""]
    lines += [f"| {' | '.join(headers)} |", f"|{'|'.join(alignments)}|", *rows]
    return "\n".join(lines)
