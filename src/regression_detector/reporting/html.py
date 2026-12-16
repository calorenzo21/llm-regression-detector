"""The self-contained HTML report of a Candidate run against its Baseline."""

from collections.abc import Callable
from datetime import UTC, datetime
from html import escape

from ..domain.baseline_gate import BaselineComparison
from ..domain.models import CaseDiff, CaseOutcome, CaseResult, FigureDelta, FootprintDelta, GateStatus, RunDiff
from ..domain.records import RunRecord

_BANNER = {
    GateStatus.OK: ("✅ OK", "#1a7f37"),
    GateStatus.WARNING: ("⚠️ WARNING", "#9a6700"),
    GateStatus.CRITICAL: ("🚨 CRITICAL", "#cf222e"),
}

_CASE_HEADER = (
    "<tr><th>Case</th><th>Email</th><th>Expected</th><th>Baseline</th><th>Candidate</th>"
    "<th>Baseline summary</th><th>Candidate summary</th></tr>"
)


def _head(title: str, banner_color: str) -> str:
    """The page up to its body, with the styles every report shares."""
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>{escape(title)}</title>
<style>
  body {{ font-family: -apple-system, 'Segoe UI', sans-serif; margin: 2rem auto; max-width: 1080px;
         color: #1f2328; padding: 0 1rem; }}
  .banner {{ background: {banner_color}; color: #fff; padding: .8rem 1.2rem; border-radius: 8px;
             font-size: 1.25rem; font-weight: 700; }}
  table {{ border-collapse: collapse; width: 100%; margin: 1rem 0; font-size: .9rem; }}
  th, td {{ border: 1px solid #d0d7de; padding: .45rem .6rem; text-align: left; vertical-align: top; }}
  th {{ background: #f6f8fa; }}
  code {{ background: #f6f8fa; padding: .1rem .3rem; border-radius: 4px; }}
  .meta td:first-child {{ font-weight: 600; width: 180px; }}
  .email {{ color: #57606a; font-size: .82rem; }}
  h2 {{ border-bottom: 1px solid #d0d7de; padding-bottom: .3rem; margin-top: 2rem; }}
</style>
</head>
<body>
"""


def _footer() -> str:
    generated = datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")
    return f"""<p style="color:#57606a;font-size:.8rem;margin-top:2rem">Generated {generated} · regression-detector</p>
</body>
</html>"""


def _case_rows(flipped: list[CaseDiff], emails: dict[str, str], candidate_summaries: dict[str, str]) -> str:
    """A row per flipped case, with its email and the Candidate run's summary, which the outcomes lack."""
    rows = []
    for case in flipped:
        email = escape(emails.get(case.candidate.case_id, "—")[:180])
        rows.append(
            f"<tr><td><code>{escape(case.candidate.case_id)}</code></td>"
            f"<td class='email'>{email}</td>"
            f"<td>{case.candidate.expected_category}</td>"
            f"<td>{_prediction(case.baseline)}</td>"
            f"<td>{_prediction(case.candidate)}</td>"
            f"<td class='email'>{_summary(case.baseline)}</td>"
            f"<td class='email'>{escape(candidate_summaries.get(case.candidate.case_id, '—')[:140])}</td></tr>"
        )
    return "\n".join(rows) or "<tr><td colspan='7'>(none)</td></tr>"


def _flaky_rows(flaky: list[CaseDiff], emails: dict[str, str]) -> str:
    """A row per Flaky case, with its email and every vote in both Runs."""
    rows = [
        f"<tr><td><code>{escape(case.candidate.case_id)}</code></td>"
        f"<td class='email'>{escape(emails.get(case.candidate.case_id, '—')[:180])}</td>"
        f"<td>{case.candidate.expected_category}</td>"
        f"<td>{_votes(case.baseline)}</td><td>{_votes(case.candidate)}</td></tr>"
        for case in flaky
    ]
    return "\n".join(rows) or "<tr><td colspan='5'>(none)</td></tr>"


def _invalid_vote_rows(cases: tuple[CaseOutcome, ...], emails: dict[str, str]) -> str:
    """A row per case with a repeat that returned no valid category, with its email and every vote."""
    rows = [
        f"<tr><td><code>{escape(case.case_id)}</code></td>"
        f"<td class='email'>{escape(emails.get(case.case_id, '—')[:180])}</td>"
        f"<td>{case.expected_category}</td><td>{_votes(case)}</td></tr>"
        for case in cases
    ]
    return "\n".join(rows) or "<tr><td colspan='4'>(none)</td></tr>"


def _prediction(case: CaseOutcome) -> str:
    """The category a case predicted, or that its repeats reached none."""
    return case.predicted_category or "no majority"


def _votes(case: CaseOutcome) -> str:
    """Each repeat's vote, in the order the repeats ran."""
    return ", ".join(vote.category or "invalid" for vote in case.votes)


def _summary(case: CaseOutcome) -> str:
    """The predicted summary, which a Baseline file doesn't keep."""
    return escape(case.predicted_summary[:140]) if isinstance(case, CaseResult) else "—"


def render_gate_report(
    candidate: RunRecord,
    baseline: RunRecord,
    comparison: BaselineComparison,
    emails: dict[str, str],
    candidate_summaries: dict[str, str],
) -> str:
    """The report of a Suite's Candidate run against its Baseline: what each Run evaluated, the signals
    behind the Gate status, the scorecard per category and the Judge mean, both Footprints, every case
    that flipped, every Flaky case, and every case with an invalid vote.

    `emails` and `candidate_summaries` map case ids to the Golden dataset's emails and the Candidate
    run's summaries, which the records leave out.
    """
    diff, decision = comparison.diff, comparison.decision
    invalid = tuple(case for case in candidate.cases if case.invalid_votes)
    banner_text, banner_color = _BANNER[decision.status]
    signals = "".join(f"<li><b>{signal.status.upper()}</b> {escape(signal.describe())}</li>" for signal in decision.signals)
    return f"""{_head(f"Regression gate — {candidate.suite.name} — {candidate.created_at:%Y-%m-%d %H:%M}", banner_color)}
<div class="banner">{banner_text} — overall Δ {diff.global_delta * 100:+.2f} pts</div>

<h2>What changed</h2>
<table class="meta">
  <tr><td>Suite</td><td>{escape(candidate.suite.name)}, version <code>{candidate.suite.version[:12]}</code>
      (the same in both Runs)</td></tr>
  <tr><td>Variant</td><td>{_variant(baseline)} →<br>{_variant(candidate)}</td></tr>
  <tr><td>Runs</td><td>{baseline.created_at:%Y-%m-%d %H:%M} → {candidate.created_at:%Y-%m-%d %H:%M} UTC</td></tr>
  <tr><td>Commits</td><td><code>{_commit(baseline)}</code> → <code>{_commit(candidate)}</code></td></tr>
</table>

<h2>Signals</h2>
<ul>{signals or "<li>None: the Candidate run matches its Baseline case by case.</li>"}</ul>

<h2>Scorecard</h2>
<table>
  <tr><th>Segment</th><th>Cases</th><th>Baseline</th><th>Candidate</th><th>Δ</th></tr>
  {_score_row("<b>Overall</b>", len(candidate.cases), diff.baseline_accuracy, diff.candidate_accuracy)}
  {_category_rows(diff)}
  {_judge_mean_row(diff, candidate)}
</table>

<h2>Footprint</h2>
<p>Latency, tokens and Estimated cost, against the Baseline's. They never change the Gate status.</p>
<table>
  <tr><th>Figure</th><th>Baseline</th><th>Candidate</th><th>Δ</th></tr>
  {_footprint_rows(comparison.footprint)}
</table>

<h2>🔴 Regressions ({len(diff.regressions)})</h2>
<table>
  {_CASE_HEADER}
  {_case_rows(diff.regressions, emails, candidate_summaries)}
</table>

<h2>🟢 Improvements ({len(diff.improvements)})</h2>
<table>
  {_CASE_HEADER}
  {_case_rows(diff.improvements, emails, candidate_summaries)}
</table>

<h2>🟡 Flaky cases ({len(diff.flaky)})</h2>
<p>Cases whose repeats disagreed in either Run. A Regression on one warns, but never blocks.</p>
<table>
  <tr><th>Case</th><th>Email</th><th>Expected</th><th>Baseline votes</th><th>Candidate votes</th></tr>
  {_flaky_rows(diff.flaky, emails)}
</table>

<h2>⚪ Cases with invalid votes ({len(invalid)})</h2>
<p>Cases of the Candidate run with a repeat whose answer named no valid category. Each such vote counts against its
case.</p>
<table>
  <tr><th>Case</th><th>Email</th><th>Expected</th><th>Candidate votes</th></tr>
  {_invalid_vote_rows(invalid, emails)}
</table>

{_footer()}"""


def _variant(record: RunRecord) -> str:
    variant = record.variant
    parameters = "".join(f", {escape(name)} {value:g}" for name, value in variant.parameters.model_dump().items())
    return (
        f"{escape(variant.provider)} <code>{escape(variant.model)}</code>, {escape(variant.prompt_file)}{parameters} "
        f"(fingerprint <code>{variant.fingerprint[:12]}</code>)"
    )


def _commit(record: RunRecord) -> str:
    return record.source_commit[:12] if record.source_commit else "—"


def _category_rows(diff: RunDiff) -> str:
    return "\n".join(
        _score_row(f"category · {category}", scores.cases, scores.baseline_accuracy, scores.candidate_accuracy)
        for category, scores in diff.categories.items()
    )


def _judge_mean_row(diff: RunDiff, candidate: RunRecord) -> str:
    """The Judge mean in both Runs and its delta on the 1-5 scale, with how many cases the Judge scored in the Candidate
    run; nothing when neither Run has one."""
    if diff.baseline_judge_mean is None and diff.candidate_judge_mean is None:
        return ""
    scored = sum(1 for case in candidate.cases if case.judge_score is not None)
    delta = diff.judge_mean_delta
    color = "#57606a" if not delta else "#cf222e" if delta < 0 else "#1a7f37"
    return (
        f"<tr><td><b>Judge mean</b></td><td>{scored}</td><td>{_mean(diff.baseline_judge_mean)}</td>"
        f"<td>{_mean(diff.candidate_judge_mean)}</td>"
        f"<td style='color:{color};font-weight:600'>{f'{delta:+.2f}' if delta is not None else 'unavailable'}</td></tr>"
    )


def _mean(value: float | None) -> str:
    return f"{value:.2f}" if value is not None else "unavailable"


def _score_row(label: str, cases: int, baseline_accuracy: float, candidate_accuracy: float) -> str:
    delta = candidate_accuracy - baseline_accuracy
    color = "#cf222e" if delta < 0 else "#1a7f37" if delta > 0 else "#57606a"
    return (
        f"<tr><td>{label}</td><td>{cases}</td><td>{baseline_accuracy:.2%}</td><td>{candidate_accuracy:.2%}</td>"
        f"<td style='color:{color};font-weight:600'>{delta * 100:+.2f} pts</td></tr>"
    )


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


def _footprint_rows(footprint: FootprintDelta) -> str:
    rows = []
    for name, label, unit in _FIGURES:
        figure: FigureDelta = getattr(footprint, name)
        delta = figure.delta
        # Every figure is a cost: a rise is red
        color = "#57606a" if not delta else "#cf222e" if delta > 0 else "#1a7f37"
        rows.append(
            f"<tr><td>{label}</td><td>{_figure(figure.baseline, unit)}</td><td>{_figure(figure.candidate, unit)}</td>"
            f"<td style='color:{color};font-weight:600'>{_figure(delta, unit, signed=True)}</td></tr>"
        )
    return "\n  ".join(rows)
