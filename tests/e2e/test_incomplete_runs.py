"""When a provider failure stops a Run, gate exits 4 with no gate decision, and what completed is kept as an incomplete
Run: in the JSON report and in Run history, never with a Gate status."""

import json
from pathlib import Path

import pytest

from regression_detector.repositories.run_history import RunHistory

from .conftest import classify

REPORT = Path("reports/email-triage.json")
HTML_REPORT = Path("reports/email-triage.html")
MARKDOWN_REPORT = Path("reports/email-triage.md")


@pytest.fixture
def stalled(email_triage, ollama, monkeypatch):
    """email-triage against a matching Baseline, its first case stalling past the LLM timeout on every call, so its
    retries run out while every other case is scored."""
    monkeypatch.setenv("LLM__TIMEOUT_SECONDS", "0.05")
    email_triage.baseline()
    classify(email_triage, ollama)
    ollama.stalls(email_triage.cases[0].email, seconds=1, times=100)
    return email_triage


def test_when_retries_run_out_the_gate_exits_4_with_no_gate_decision(stalled, gate):
    result = gate()

    assert result.exit_code == 4
    assert "did not answer within 0.05s (gave up after 3 retries)" in result.stderr
    assert "The Run stopped with 7 of 8 cases scored, so there is no gate decision." in result.stderr
    assert "Gate status" not in result.stdout


def test_the_json_report_keeps_the_scored_cases_as_an_incomplete_run_without_a_gate_status(stalled, gate):
    gate()

    report = json.loads(REPORT.read_text())
    assert (report["status"], report["comparison"], report["signals"]) == (None, None, [])
    assert report["candidate"]["complete"] is False
    assert [case["case_id"] for case in report["candidate"]["cases"]] == [case.id for case in stalled.cases[1:]]
    assert not HTML_REPORT.exists()


def test_a_previous_gates_reports_do_not_outlive_a_gate_that_stopped(email_triage, ollama, gate, monkeypatch):
    email_triage.baseline()
    classify(email_triage, ollama)
    assert gate().exit_code == 0
    monkeypatch.setenv("LLM__TIMEOUT_SECONDS", "0.05")
    ollama.stalls(email_triage.cases[0].email, seconds=1, times=100)

    gate()

    assert json.loads(REPORT.read_text())["status"] is None
    assert not HTML_REPORT.exists()


def test_a_run_that_scored_no_case_leaves_no_report(email_triage, ollama, gate):
    email_triage.baseline()
    classify(email_triage, ollama)
    assert gate().exit_code == 0
    for case in email_triage.cases:
        ollama.fails_with(case.email, 404)

    result = gate()

    assert result.exit_code == 4
    assert "The Run stopped with 0 of 8 cases scored, so there is no gate decision. Nothing was kept." in result.stderr
    assert not REPORT.exists()
    assert not HTML_REPORT.exists()
    # The previous gate's Markdown would claim its Gate status in the PR comment
    assert not MARKDOWN_REPORT.exists()


def test_run_history_keeps_the_scored_cases_as_an_incomplete_run(stalled, gate):
    result = gate()

    # The CLI lists no cases, so the Run is read back through Run history itself, at the default URL
    with RunHistory("sqlite:///results/eval.db") as history:
        stored = history.latest_run()
    assert stored.complete is False
    assert {case.case_id for case in stored.result_cases} == {case.id for case in stalled.cases[1:]}
    assert "reports/email-triage.json and Run history keep it as an incomplete Run." in result.stderr


def test_history_marks_an_incomplete_run(stalled, gate, run_cli):
    gate()

    text = run_cli("history")
    [listed] = json.loads(run_cli("history", "--format", "json").stdout)["runs"]

    assert "100.00%*" in text.stdout
    assert "* Incomplete run: a provider failure stopped it" in text.stdout
    assert listed["complete"] is False


def test_drift_leaves_out_incomplete_runs(email_triage, ollama, gate, run_cli, monkeypatch):
    monkeypatch.setenv("DRIFT_WINDOW", "1")
    classify(email_triage, ollama)
    gate()
    # Every case scored before the stop is wrong: counted, the Run would make the moving average drift
    monkeypatch.setenv("LLM__TIMEOUT_SECONDS", "0.05")
    classify(email_triage, ollama, as_category="general")
    ollama.stalls(email_triage.cases[0].email, seconds=1, times=100)
    gate()

    result = run_cli("drift")

    assert result.exit_code == 0
    assert "the moving average of the last 1 Runs is 100.00%" in result.stdout


def test_promote_refuses_an_incomplete_run_and_leaves_the_baseline_alone(stalled, gate, run_cli):
    baseline = stalled.baseline_file.read_text()
    gate()

    result = run_cli("promote", "email-triage", "--run", str(REPORT))
    as_json = run_cli("promote", "email-triage", "--run", str(REPORT), "--format", "json")

    assert result.exit_code == 1
    assert "Promotion refused: the Run is incomplete" in result.stdout
    assert json.loads(as_json.stdout)["refusal"] == "incomplete"
    assert stalled.baseline_file.read_text() == baseline
