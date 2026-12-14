"""The HTML report a gate writes next to its result."""

from regression_detector.domain.diff import diff_runs
from regression_detector.domain.models import Category, GateStatus
from regression_detector.reporting.html import generate_html_report

B, T = Category.BILLING, Category.TECHNICAL


def test_the_report_is_written_in_english(tmp_path, factory):
    baseline = factory({"b1": (B, B), "t1": (T, T)})
    candidate = factory({"b1": (B, T), "t1": (T, T)})
    diff = diff_runs(baseline, candidate)

    report = generate_html_report(baseline, candidate, diff, GateStatus.WARNING, trend=[], out_dir=str(tmp_path)).read_text()

    assert '<html lang="en">' in report
    for heading in ("What changed", "Scorecard", "Regressions (1)", "Improvements (0)", "Trend"):
        assert f"{heading}</h2>" in report
    assert "<th>Case</th><th>Email</th><th>Expected</th><th>Baseline</th><th>Candidate</th>" in report


def _scored(run, score):
    cases = [case.model_copy(update={"summary_score": score}) for case in run.result_cases]
    return run.model_copy(update={"result_cases": cases})


def test_the_report_shows_the_judges_mean_score_when_both_runs_were_scored(tmp_path, factory):
    outcomes = {"b1": (B, B), "t1": (T, T)}
    baseline, candidate = _scored(factory(outcomes), 4), _scored(factory(outcomes), 3)
    diff = diff_runs(baseline, candidate)

    report = generate_html_report(baseline, candidate, diff, GateStatus.OK, trend=[], out_dir=str(tmp_path)).read_text()

    assert "<b>Mean summary score (Judge, 1 to 5):</b> 4.00 → 3.00 (Δ -1.00)" in report
