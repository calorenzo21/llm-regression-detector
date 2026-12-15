"""Flaky cases end to end: a case whose repeats disagree is listed in every report, and its Regression warns but never blocks.

Every case repeats 3 times. The fake Ollama answers an email the same way on
every repeat, unless a test scripts its answers in turn.
"""

import json
import re

from .conftest import classify


def _table_row(output: str, *cells: str) -> bool:
    """Whether a table has a row with `cells` in order."""
    return re.search(r"\s+".join(re.escape(cell) for cell in cells), output) is not None


def test_a_regression_critical_only_through_a_flaky_case_warns_and_passes(email_triage, ollama, gate):
    email_triage.baseline()
    classify(email_triage, ollama)
    # Two of billing-001's three repeats answer technical: a Regression, by repeats that disagree.
    # Steady, it would block: 12.5 pts overall and 50 in billing.
    ollama.classifies_in_turn(email_triage.cases[0].email, ["technical", "billing", "technical"])

    result = gate()

    assert result.exit_code == 0
    assert (
        "WARNING  Overall accuracy dropped 12.50 pts (critical above 8 pts, but only through Flaky cases, which never block)"
        in result.stdout
    )
    assert (
        "WARNING  Category collapse in billing: dropped 50.00 pts "
        "(critical above 25 pts, but only through Flaky cases, which never block)" in result.stdout
    )
    assert "WARNING  1 Regression (warning at any)" in result.stdout
    assert "Gate status: WARNING" in result.stdout


def test_the_text_lists_each_flaky_case_with_its_votes_in_both_runs(email_triage, ollama, gate):
    email_triage.baseline({"technical-001": ("technical", "account", "technical")})
    classify(email_triage, ollama)
    ollama.classifies_in_turn(email_triage.cases[0].email, ["billing", "general", "billing"])

    result = gate()

    assert result.exit_code == 0
    assert "Flaky cases (2)" in result.stdout
    # One row per Run keeps the votes whole at CI's 80 columns
    assert _table_row(result.stdout, "Case", "Expected", "Run", "Votes")
    assert _table_row(
        result.stdout,
        *("billing-001", "billing", "Baseline", "billing, billing, billing", "Candidate", "billing, general, billing"),
    )
    assert _table_row(
        result.stdout,
        *("technical-001", "technical", "Baseline", "technical, account, technical"),
        *("Candidate", "technical, technical, technical"),
    )
    assert "Gate status: OK" in result.stdout


def test_a_run_whose_repeats_all_agree_has_no_flaky_cases(email_triage, ollama, gate):
    email_triage.baseline()
    classify(email_triage, ollama)

    result = gate()

    assert "Flaky cases: none" in result.stdout


def test_a_case_whose_repeats_reach_no_majority_fails_and_shows_it(email_triage, ollama, gate):
    email_triage.baseline()
    classify(email_triage, ollama)
    ollama.classifies_in_turn(email_triage.cases[0].email, ["technical", "account", "general"])

    result = gate()

    assert result.exit_code == 0
    assert "Regressions (1)" in result.stdout
    assert _table_row(result.stdout, "billing-001", "billing", "billing", "no majority")
    assert "Gate status: WARNING" in result.stdout


def test_without_a_baseline_the_candidate_runs_flaky_cases_are_listed(email_triage, ollama, gate):
    classify(email_triage, ollama)
    ollama.classifies_in_turn(email_triage.cases[0].email, ["billing", "general", "billing"])

    result = gate()

    assert result.exit_code == 3
    assert "Flaky cases (1)" in result.stdout
    assert _table_row(result.stdout, "Case", "Expected", "Votes")
    assert _table_row(result.stdout, "billing-001", "billing", "billing, general, billing")


def test_the_json_names_the_flaky_cases_and_marks_their_regressions_and_signals(email_triage, ollama, gate):
    email_triage.baseline()
    classify(email_triage, ollama)
    ollama.classifies_in_turn(email_triage.cases[0].email, ["technical", "billing", "technical"])

    document = json.loads(gate("--format", "json").stdout)

    assert document["status"] == "warning"
    assert document["comparison"]["flaky_cases"] == [
        {
            "case_id": "billing-001",
            "expected": "billing",
            "baseline": ["billing", "billing", "billing"],
            "candidate": ["technical", "billing", "technical"],
        }
    ]
    assert document["comparison"]["regressions"] == [
        {"case_id": "billing-001", "expected": "billing", "baseline": "billing", "candidate": "technical", "flaky": True}
    ]
    assert [(signal["signal"], signal["status"], signal["flaky"]) for signal in document["signals"]] == [
        ("overall_drop", "warning", True),
        ("category_collapse", "warning", True),
        ("regressions", "warning", False),
    ]
    [case] = [case for case in document["candidate"]["cases"] if case["case_id"] == "billing-001"]
    assert (case["predicted_category"], case["success"], case["flaky"]) == ("technical", False, True)
    assert [vote["category"] for vote in case["votes"]] == ["technical", "billing", "technical"]


def test_the_html_report_lists_the_flaky_cases_with_the_summary_of_the_majority(email_triage, ollama, gate, tmp_path):
    email_triage.baseline()
    classify(email_triage, ollama)
    # The first repeat answers billing, but the majority technical
    ollama.classifies_in_turn(email_triage.cases[0].email, ["billing", "technical", "technical"])

    gate()

    html = (tmp_path / "reports" / "email-triage.html").read_text()
    assert "Flaky cases (1)</h2>" in html
    assert "<td>billing, billing, billing</td><td>billing, technical, technical</td>" in html
    assert "only through Flaky cases, which never block" in html
    # The Regression shows the summary of a repeat that voted its prediction
    assert "Summarised as technical." in html
    assert "Summarised as billing." not in html


def test_a_promoted_baseline_records_its_flaky_cases_and_their_votes(email_triage, ollama, gate, run_cli):
    classify(email_triage, ollama)
    ollama.classifies_in_turn(email_triage.cases[0].email, ["billing", "general", "billing"])
    gate()

    run_cli("promote", "email-triage", "--run", "reports/email-triage.json")

    baseline = json.loads(email_triage.baseline_file.read_text())
    [case] = [case for case in baseline["cases"] if case["case_id"] == "billing-001"]
    assert (case["predicted_category"], case["success"], case["flaky"]) == ("billing", True, True)
    assert [vote["category"] for vote in case["votes"]] == ["billing", "general", "billing"]
