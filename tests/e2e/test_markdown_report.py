"""The Markdown report gate writes for the PR comment and the step summary: its sections, in every outcome.

The tests read the report section by section, by its headings, and look for what each section says, never for how
its tables or lists are drawn.
"""

import re
from pathlib import Path

from regression_detector.domain.models import CallStats

from .conftest import classify

MARKDOWN = Path("reports/email-triage.md")


def _sections() -> dict[str, str]:
    """The Markdown report's sections, each heading's text without its markup to the lines below it."""
    sections: dict[str, str] = {}
    heading = ""
    for line in MARKDOWN.read_text().splitlines():
        if line.startswith("#"):
            heading = line.lstrip("#").strip()
            sections[heading] = ""
        elif heading:
            sections[heading] += line + "\n"
    return sections


def _section(name: str) -> str:
    """The section whose heading starts with `name`, such as "Regressions" for "Regressions (2)"."""
    [body] = [body for heading, body in _sections().items() if heading.startswith(name)]
    return body


def _has_line(section: str, *values: str) -> bool:
    """Whether one line of `section` holds `values` in order, whatever lies between them."""
    return any(re.search(".*".join(re.escape(value) for value in values), line) for line in section.splitlines())


def test_the_markdown_report_shows_the_gate_status_and_the_signals_behind_it(email_triage, ollama, gate):
    email_triage.baseline()
    classify(email_triage, ollama, as_category="general")

    assert gate().exit_code == 1

    status = _section("Gate status")
    assert "CRITICAL" in status
    assert "Overall accuracy dropped 75.00 pts (critical above 8 pts)" in status
    assert "Category collapse in billing: dropped 100.00 pts (critical above 25 pts)" in status
    assert "6 Regressions (warning at any)" in status


def test_the_markdown_report_shows_each_categorys_cases_and_accuracy_in_both_runs(email_triage, ollama, gate):
    email_triage.baseline()
    classify(email_triage, ollama, as_category="general")

    gate()

    categories = _section("Accuracy")
    assert _has_line(categories, "Overall", "8", "100.00%", "25.00%", "-75.00 pts")
    assert _has_line(categories, "billing", "2", "100.00%", "0.00%", "-100.00 pts")
    assert _has_line(categories, "general", "2", "100.00%", "100.00%", "+0.00 pts")


def test_the_markdown_report_lists_the_regressions_improvements_and_flaky_cases(email_triage, ollama, gate):
    email_triage.baseline({"account-001": "general"})
    classify(email_triage, ollama, except_for={"billing-001": "technical"})
    ollama.classifies_in_turn(email_triage.cases[2].email, ["technical", "account", "technical"])

    gate()

    assert _has_line(_section("Regressions"), "billing-001", "billing", "billing", "technical")
    assert _has_line(_section("Improvements"), "account-001", "account", "general", "account")
    assert _has_line(_section("Flaky cases"), "technical-001", "technical, account, technical")


def test_the_markdown_report_shows_the_judge_mean_in_both_runs_and_its_delta(email_triage, ollama, anthropic, gate):
    email_triage.judged_by()
    email_triage.baseline(judge_scores=4)
    for case, score in zip(email_triage.cases, [3, 3, 4, 4, 4, 4, 4, 4], strict=True):
        ollama.classifies(case.email, case.expected_category, summary=f"Summary of {case.id}.")
        anthropic.judges(f"Summary of {case.id}.", score)

    gate()

    assert _has_line(_section("Judge mean"), "4.00", "3.75", "-0.25")


def test_the_markdown_report_shows_the_footprint_against_the_baselines(email_triage, ollama, gate):
    # USD per million input and output tokens. Each Baseline call took 200 ms, 100 input and 20 output tokens; each fake
    # Ollama call takes 250 ms, 120 and 30. The 8 cases repeat 3 times: 24 calls in each Run.
    email_triage.priced((100, 500))
    email_triage.baseline(call=CallStats(latency_ms=200, input_tokens=100, output_tokens=20))
    classify(email_triage, ollama)

    gate()

    footprint = _section("Footprint")
    assert _has_line(footprint, "Latency p50", "200 ms", "250 ms", "+50 ms")
    assert _has_line(footprint, "Latency p95", "200 ms", "250 ms", "+50 ms")
    assert _has_line(footprint, "Tokens", "2,880", "3,600", "+720")
    assert _has_line(footprint, "Estimated cost", "$0.4800", "$0.6480", "+$0.1680")
