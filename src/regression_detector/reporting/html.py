"""The self-contained HTML report of a Candidate run against its Baseline."""

from datetime import UTC, datetime
from html import escape
from pathlib import Path

from ..domain.gate import GateDecision, Signal, TriggeredSignal
from ..domain.metrics import accuracy, avg_summary_score
from ..domain.models import CaseDiff, CaseOutcome, CaseResult, Category, Dataset, Difficulty, GateStatus, Run, RunDiff, RunSummary
from ..domain.records import RunRecord

REPORTS_DIR = "reports"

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
  .bar-row {{ display: flex; align-items: center; gap: .6rem; margin: .25rem 0; }}
  .bar-label {{ width: 300px; font-size: .8rem; color: #57606a; }}
  .bar-track {{ flex: 1; background: #eaeef2; border-radius: 4px; height: 14px; }}
  .bar {{ background: #0969da; height: 100%; border-radius: 4px; }}
  .bar-value {{ width: 55px; font-size: .82rem; font-weight: 600; }}
  .drift-bad {{ color: #9a6700; font-weight: 600; }}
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


def _emails(dataset: Dataset | None, candidate: Run) -> dict[str, str]:
    """Each case's email, when `dataset` is the Golden dataset the Run scored."""
    if dataset is None or dataset.hash != candidate.dataset_hash:
        return {}
    return {dataset_case.id: dataset_case.email for dataset_case in dataset.cases}


def _case_rows(flipped: list[CaseDiff], emails: dict[str, str]) -> str:
    rows = []
    for case in flipped:
        email = escape(emails.get(case.candidate.case_id, "—")[:180])
        rows.append(
            f"<tr><td><code>{escape(case.candidate.case_id)}</code></td>"
            f"<td class='email'>{email}</td>"
            f"<td>{case.candidate.expected_category}</td>"
            f"<td>{case.baseline.predicted_category}</td>"
            f"<td>{case.candidate.predicted_category}</td>"
            f"<td class='email'>{_summary(case.baseline)}</td>"
            f"<td class='email'>{_summary(case.candidate)}</td></tr>"
        )
    return "\n".join(rows) or "<tr><td colspan='7'>(none)</td></tr>"


def _summary(case: CaseOutcome) -> str:
    """The predicted summary, which a Baseline file doesn't keep."""
    return escape(case.predicted_summary[:140]) if isinstance(case, CaseResult) else "—"


def _scorecard_rows(baseline: Run, candidate: Run) -> str:
    def row(label: str, baseline_accuracy: float, candidate_accuracy: float) -> str:
        delta = candidate_accuracy - baseline_accuracy
        color = "#cf222e" if delta < 0 else "#1a7f37" if delta > 0 else "#57606a"
        return (
            f"<tr><td>{label}</td><td>{baseline_accuracy:.2%}</td><td>{candidate_accuracy:.2%}</td>"
            f"<td style='color:{color};font-weight:600'>{delta * 100:+.2f} pts</td></tr>"
        )

    rows = [row("<b>Overall</b>", accuracy(baseline.result_cases), accuracy(candidate.result_cases))]
    for category in Category:
        rows.append(
            row(
                f"category · {category}",
                accuracy(baseline.result_cases, category=category),
                accuracy(candidate.result_cases, category=category),
            )
        )
    for difficulty in Difficulty:
        rows.append(
            row(
                f"difficulty · {difficulty}",
                accuracy(baseline.result_cases, difficulty=difficulty),
                accuracy(candidate.result_cases, difficulty=difficulty),
            )
        )
    return "\n".join(rows)


def _trend_bars(summaries: list[RunSummary]) -> str:
    if not summaries:
        return "<p>(no stored Runs)</p>"
    bars = []
    for summary in summaries:
        run_accuracy = summary.accuracy or 0
        bars.append(
            "<div class='bar-row'>"
            f"<span class='bar-label'>{summary.timestamp:%Y-%m-%d %H:%M} · v{summary.prompt_version} · "
            f"{escape(summary.model)}</span>"
            f"<div class='bar-track'><div class='bar' style='width:{run_accuracy * 100:.1f}%'></div></div>"
            f"<span class='bar-value'>{run_accuracy:.1%}</span></div>"
        )
    return "\n".join(bars)


def generate_html_report(
    baseline: Run,
    candidate: Run,
    diff: RunDiff,
    status: GateStatus,
    trend: list[RunSummary],
    drift: tuple[bool, float | None] = (False, None),
    dataset: Dataset | None = None,
    out_dir: str = REPORTS_DIR,
) -> Path:
    banner_text, banner_color = _BANNER[status]
    drift_detected, moving_average = drift
    drift_html = (
        f"<p class='drift-bad'>⚠️ Drift detected: the moving average ({moving_average:.2%}) fell below its threshold.</p>"
        if drift_detected
        else (
            f"<p>Moving average: {moving_average:.2%}, no drift.</p>"
            if moving_average is not None
            else "<p>(not enough stored Runs yet to check drift)</p>"
        )
    )
    judge_html = ""
    baseline_score = avg_summary_score(baseline.result_cases)
    candidate_score = avg_summary_score(candidate.result_cases)
    if baseline_score is not None and candidate_score is not None:
        judge_html = (
            f"<p><b>Mean summary score (Judge, 1 to 5):</b> "
            f"{baseline_score:.2f} → {candidate_score:.2f} "
            f"(Δ {candidate_score - baseline_score:+.2f})</p>"
        )

    html = f"""{_head(f"Regression gate — {candidate.timestamp:%Y-%m-%d %H:%M}", banner_color)}
<div class="banner">{banner_text} — overall Δ {diff.global_delta * 100:+.2f} pts</div>

<h2>What changed</h2>
<table class="meta">
  <tr><td>Model</td><td>{escape(baseline.model)} → {escape(candidate.model)}</td></tr>
  <tr><td>Prompt</td><td>v{baseline.prompt_version} (<code>{baseline.prompt_hash[:12]}</code>) →
      v{candidate.prompt_version} (<code>{candidate.prompt_hash[:12]}</code>)</td></tr>
  <tr><td>Golden dataset</td><td><code>{candidate.dataset_hash[:12]}</code> (the same in both Runs)</td></tr>
  <tr><td>Runs</td><td>{baseline.timestamp:%Y-%m-%d %H:%M} → {candidate.timestamp:%Y-%m-%d %H:%M} UTC</td></tr>
</table>
{judge_html}

<h2>Scorecard</h2>
<table>
  <tr><th>Segment</th><th>Baseline</th><th>Candidate</th><th>Δ</th></tr>
  {_scorecard_rows(baseline, candidate)}
</table>

<h2>🔴 Regressions ({len(diff.regressions)})</h2>
<table>
  {_CASE_HEADER}
  {_case_rows(diff.regressions, _emails(dataset, candidate))}
</table>

<h2>🟢 Improvements ({len(diff.improvements)})</h2>
<table>
  {_CASE_HEADER}
  {_case_rows(diff.improvements, _emails(dataset, candidate))}
</table>

<h2>Trend{f" (last {len(trend)} Runs)" if trend else ""}</h2>
{_trend_bars(trend)}
{drift_html}

{_footer()}"""

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"eval-report-{candidate.timestamp.strftime('%Y%m%d-%H%M%S')}.html"
    path.write_text(html, encoding="utf-8")
    return path


def write_gate_report(
    path: Path,
    candidate: RunRecord,
    baseline: RunRecord,
    diff: RunDiff,
    decision: GateDecision,
    emails: dict[str, str],
) -> Path:
    """Write the report of a Suite's Candidate run against its Baseline to `path`: what each Run evaluated,
    the signals behind the Gate status, the scorecard per category, and every case that flipped."""
    banner_text, banner_color = _BANNER[decision.status]
    signals = "".join(f"<li><b>{signal.status.upper()}</b> {escape(describe_signal(signal))}</li>" for signal in decision.signals)
    html = f"""{_head(f"Regression gate — {candidate.suite.name} — {candidate.created_at:%Y-%m-%d %H:%M}", banner_color)}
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
</table>

<h2>🔴 Regressions ({len(diff.regressions)})</h2>
<table>
  {_CASE_HEADER}
  {_case_rows(diff.regressions, emails)}
</table>

<h2>🟢 Improvements ({len(diff.improvements)})</h2>
<table>
  {_CASE_HEADER}
  {_case_rows(diff.improvements, emails)}
</table>

{_footer()}"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(html, encoding="utf-8")
    return path


def describe_signal(signal: TriggeredSignal) -> str:
    """A triggered signal in words, with its value and the threshold it reached."""
    match signal.signal:
        case Signal.OVERALL_DROP:
            return f"Overall accuracy dropped {signal.value:.2f} pts ({signal.status} at {signal.threshold:g} pts)"
        case Signal.CATEGORY_COLLAPSE:
            return (
                f"Category collapse in {signal.category}: dropped {signal.value:.2f} pts "
                f"({signal.status} at {signal.threshold:g} pts)"
            )
        case Signal.REGRESSIONS:
            count = int(signal.value)
            return f"{count} Regression{'s' if count != 1 else ''} ({signal.status} at any)"


def _variant(record: RunRecord) -> str:
    variant = record.variant
    return (
        f"{escape(variant.provider)} <code>{escape(variant.model)}</code>, {escape(variant.prompt_file)}, "
        f"temperature {variant.parameters.temperature:g} (fingerprint <code>{variant.fingerprint[:12]}</code>)"
    )


def _commit(record: RunRecord) -> str:
    return record.source_commit[:12] if record.source_commit else "—"


def _category_rows(diff: RunDiff) -> str:
    return "\n".join(
        _score_row(f"category · {category}", scores.cases, scores.baseline_accuracy, scores.candidate_accuracy)
        for category, scores in diff.categories.items()
    )


def _score_row(label: str, cases: int, baseline_accuracy: float, candidate_accuracy: float) -> str:
    delta = candidate_accuracy - baseline_accuracy
    color = "#cf222e" if delta < 0 else "#1a7f37" if delta > 0 else "#57606a"
    return (
        f"<tr><td>{label}</td><td>{cases}</td><td>{baseline_accuracy:.2%}</td><td>{candidate_accuracy:.2%}</td>"
        f"<td style='color:{color};font-weight:600'>{delta * 100:+.2f} pts</td></tr>"
    )
