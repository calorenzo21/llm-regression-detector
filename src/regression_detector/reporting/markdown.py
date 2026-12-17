"""The Markdown reports CI posts verbatim as the PR comment and the job's step summary: a Suite's gate, and the trend of
its Baselines when the PR promotes."""

from datetime import UTC
from pathlib import PurePath

from ..domain.baseline_gate import GateResult, PromotionReason
from ..domain.gate import TriggeredSignal
from ..domain.models import CaseDiff, CaseOutcome, FigureDelta, FootprintDelta, GateStatus, RunDiff
from ..domain.promotion_drift import PromotionTrend
from ..domain.records import RunRecord
from .figures import FIGURES, figure, mean

_STATUS = {GateStatus.OK: "✅ **OK**", GateStatus.WARNING: "⚠️ **WARNING**", GateStatus.CRITICAL: "🚨 **CRITICAL**"}


def render_promotion_drift_markdown(suite: str, baseline_file: PurePath, trend: PromotionTrend) -> str:
    """The trend of a Suite's Baselines: whether it is Promotion drift, and each Baseline with the commit that promoted
    it, in full, which GitHub links."""
    mark = "🚨" if trend.detected else "✅" if trend.fall is not None else "ℹ️"  # noqa: RUF001 (the emoji, not an i)
    rows = []
    previous: float | None = None
    for promoted in trend.baselines:
        baseline, variant = promoted.baseline, promoted.baseline.variant
        change = f"{(baseline.accuracy - previous) * 100:+.2f} pts" if previous is not None else ""
        rows.append(
            f"| {promoted.commit} | {promoted.committed_at.astimezone(UTC):%Y-%m-%d %H:%M} | {variant.provider} "
            f"`{variant.model}` `{variant.fingerprint[:12]}` | {baseline.accuracy:.2%} | {change} |"
        )
        previous = baseline.accuracy
    policy = trend.policy
    return (
        "\n\n".join(
            [
                f"## Promotion drift: {suite}",
                f"{mark} **{trend.headline()}**: {trend.describe()}.",
                _table(
                    "### Baselines, the oldest first",
                    ["Promoted in commit", "On (UTC)", "Variant", "Accuracy", "Change"],
                    rows,
                    numeric_from=3,
                    note=(
                        f"Each commit that changed `{baseline_file.as_posix()}` promoted a Baseline. The trend spans the "
                        f"last {policy.window} of one Suite version, and is Promotion drift when their accuracy fell more "
                        f"than {policy.threshold:g} pts across them (`promotion_drift` in suite.yaml)."
                    ),
                ),
            ]
        )
        + "\n"
    )


def render_gate_markdown(candidate: RunRecord, baseline: RunRecord | None, result: GateResult) -> str:
    """The report of a Candidate run against its Baseline: the Gate status and the signals behind it, why Promotion is
    required when it is, each category's accuracy, the Judge mean, both Footprints, and every case that flipped or is a
    Flaky case.

    Without a comparable Baseline there is no Gate status: the report says why Promotion is required and shows the
    Candidate run's own figures.
    """
    sections = [f"## Regression gate: {candidate.suite.name}", _what_ran(candidate, baseline)]
    comparison = result.comparison
    if comparison is not None:
        sections.append(_gate_status(comparison.decision.status, comparison.decision.signals))
    if result.promotion_required is not None:
        sections.append(_promotion_required(result.promotion_required, candidate, baseline, compared=comparison is not None))
    if comparison is not None:
        diff = comparison.diff
        sections.append(_accuracy(diff))
        if diff.baseline_judge_mean is not None or diff.candidate_judge_mean is not None:
            sections.append(_judge_mean(diff, candidate))
        sections.append(_footprint(comparison.footprint))
        sections.append(_flipped("Regressions", diff.regressions))
        sections.append(_flipped("Improvements", diff.improvements))
        sections.append(_flaky(diff.flaky))
    else:
        sections += _candidate_alone(candidate)
    return "\n\n".join(sections) + "\n"


def render_incomplete_markdown(candidate: RunRecord, case_count: int, cause: str) -> str:
    """The report of an Incomplete run, which has no Gate status: how many of the Suite's `case_count` cases it scored,
    and the provider failure, `cause`, that stopped it."""
    quoted = "\n".join(f"> {line}" for line in cause.splitlines())
    return (
        f"## Regression gate: {candidate.suite.name}\n\n"
        f"{_what_ran(candidate, None)}\n\n"
        "### No gate decision\n\n"
        f"A provider failure stopped the Run with {len(candidate.cases)} of {case_count} cases scored, "
        f"so there is no Gate status:\n\n{quoted}\n\n"
        "The JSON report keeps the scored cases as an Incomplete run, which Promotion refuses. "
        "Gate the Suite again once the provider answers.\n"
    )


def _what_ran(candidate: RunRecord, baseline: RunRecord | None) -> str:
    """The Variant the Candidate run evaluated, and the Baseline's Run it was compared with: its date, and its commit in
    full, which GitHub links."""
    variant = candidate.variant
    line = f"Variant {variant.provider} `{variant.model}`, {variant.prompt_file} (fingerprint `{variant.fingerprint[:12]}`)"
    if baseline is None:
        return line + "."
    commit = f", commit {baseline.source_commit}" if baseline.source_commit else ""
    return f"{line}, against the Baseline of {baseline.created_at:%Y-%m-%d %H:%M} UTC{commit}."


def _gate_status(status: GateStatus, signals: tuple[TriggeredSignal, ...]) -> str:
    """The Gate status, and each signal that raised it with the value that triggered it."""
    listed = "\n".join(f"- **{signal.status.upper()}** {signal.describe()}" for signal in signals)
    return (
        f"### Gate status\n\n{_STATUS[status]}\n\n{listed or 'No signal: the Candidate run matches its Baseline case by case.'}"
    )


def _promotion_required(reason: PromotionReason, candidate: RunRecord, baseline: RunRecord | None, compared: bool) -> str:
    """Why the Candidate run can't pass until a Promotion, in words."""
    match reason:
        case PromotionReason.NO_BASELINE:
            why = f"Suite {candidate.suite.name} has no Baseline yet."
        case PromotionReason.OUTDATED_BASELINE:
            why = "The Baseline file has a schema this version of the gate doesn't read."
        case PromotionReason.SUITE_CHANGED:
            versions = f"`{baseline.suite.version[:12]}` → " if baseline is not None else ""
            why = (
                f"The Baseline is not comparable: the Suite version changed since it ({versions}"
                f"`{candidate.suite.version[:12]}`), so its Golden dataset or Scorers differ."
            )
        case PromotionReason.VARIANT_CHANGED:
            before = f"{_variant(baseline)} → " if baseline is not None else ""
            why = f"The Variant changed since the Baseline ({before}{_variant(candidate)})."
    consequence = (
        "The Baseline describes the Variant main ships, so a Candidate run of another Variant passes only once it is promoted."
        if compared
        else "There is no Baseline to compare the Candidate run with, so it has no Gate status."
    )
    return f"### Promotion required\n\n{why} {consequence}"


def _variant(record: RunRecord) -> str:
    variant = record.variant
    return f"{variant.provider} `{variant.model}` `{variant.fingerprint[:12]}`"


def _candidate_alone(candidate: RunRecord) -> list[str]:
    """The sections of a Candidate run that has no Baseline to compare with: its own accuracy, Judge mean, Footprint and
    Flaky cases."""
    rows = [f"| **Overall** | {len(candidate.cases)} | {candidate.accuracy:.2%} |"]
    rows += [f"| {category} | {score.cases} | {score.accuracy:.2%} |" for category, score in candidate.categories.items()]
    sections = [_table("### Accuracy by category", ["", "Cases", "Candidate"], rows, numeric_from=1)]
    if candidate.judge_mean is not None:
        scored = sum(1 for case in candidate.cases if case.judge_score is not None)
        sections.append(
            _table(
                "### Judge mean",
                ["Candidate"],
                [f"| {mean(candidate.judge_mean)} |"],
                numeric_from=0,
                note=f"The Judge's 1-5 grade of each summary, over the {scored} of {len(candidate.cases)} cases it scored.",
            )
        )
    footprint = [f"| {label} | {figure(getattr(candidate.footprint, name), unit)} |" for name, label, unit in FIGURES]
    sections.append(_table("### Footprint", ["", "Candidate"], footprint, numeric_from=1))
    sections += [f"### {title}\n\nNo Baseline to compare with." for title in ("Regressions", "Improvements")]
    flaky = [f"| `{case.case_id}` | {case.expected_category} | {_votes(case)} |" for case in candidate.cases if case.flaky]
    sections.append(
        _table(
            f"### Flaky cases ({len(flaky)})",
            ["Case", "Expected", "Votes"],
            flaky,
            note="Cases whose repeats disagreed. A Regression on one warns, but never blocks.",
        )
    )
    return sections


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
