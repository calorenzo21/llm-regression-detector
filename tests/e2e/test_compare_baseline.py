"""compare-baseline end to end: the CI gate against a fake Ollama at the HTTP edge."""

import json

import httpx

WEBHOOK = "https://hooks.slack.test/services/T000/B000/XXXX"


def _classify_every_case_as_general(suite, ollama):
    for case in suite.cases:
        ollama.classifies(case.email, "general")


def test_a_candidate_run_that_matches_the_baseline_passes_the_gate(suite, ollama, compare):
    for case in suite.cases:
        ollama.classifies(case.email, case.expected_category)

    result = compare(suite.baseline(suite.all_correct()))

    assert result.exit_code == 0
    assert "Gate status: OK" in result.stdout


def test_a_critical_regression_blocks_the_gate_and_alerts_slack(suite, ollama, http, compare, monkeypatch):
    monkeypatch.setenv("SLACK__WEBHOOK_URL", WEBHOOK)
    slack = http.slack_webhook(WEBHOOK)
    _classify_every_case_as_general(suite, ollama)

    result = compare(suite.baseline(suite.all_correct()))

    assert result.exit_code == 2
    assert len(slack.messages) == 1
    assert "CRITICAL" in slack.messages[0]
    assert "Alert sent to Slack." in result.stdout


def test_the_gate_lists_each_regression_with_its_predictions(suite, ollama, compare):
    _classify_every_case_as_general(suite, ollama)

    result = compare(suite.baseline(suite.all_correct()))

    assert "Accuracy: 100.00% → 25.00% (-75.00 pts)" in result.stdout
    assert "Regressions (3)" in result.stdout
    assert all(case_id in result.stdout for case_id in ("billing-001", "technical-001", "account-001"))
    assert "Improvements: none" in result.stdout
    assert "Gate status: CRITICAL" in result.stdout


def test_without_a_webhook_the_alert_is_printed_to_the_console(suite, ollama, compare):
    _classify_every_case_as_general(suite, ollama)

    result = compare(suite.baseline(suite.all_correct()))

    assert "Regression gate: CRITICAL" in result.stdout


def test_a_failed_slack_alert_is_reported_without_changing_the_gate_result(suite, ollama, http, compare, monkeypatch):
    monkeypatch.setenv("SLACK__WEBHOOK_URL", WEBHOOK)
    http.slack_webhook(WEBHOOK, status=500)
    _classify_every_case_as_general(suite, ollama)

    result = compare(suite.baseline(suite.all_correct()))

    assert result.exit_code == 2
    assert "Could not send the alert to Slack (Slack answered HTTP 500)" in result.stdout


def test_an_unreachable_slack_is_reported_without_revealing_the_webhook(suite, ollama, http, compare, monkeypatch):
    monkeypatch.setenv("SLACK__WEBHOOK_URL", WEBHOOK)
    http.slack_webhook(WEBHOOK, error=httpx.ConnectError(f"Connection refused by {WEBHOOK}"))
    _classify_every_case_as_general(suite, ollama)

    result = compare(suite.baseline(suite.all_correct()))

    assert result.exit_code == 2
    assert "Could not send the alert to Slack (could not reach Slack (ConnectError))" in result.stdout
    assert WEBHOOK not in result.stdout + result.stderr


def test_the_gate_reports_its_comparison_as_json(suite, ollama, compare):
    _classify_every_case_as_general(suite, ollama)

    result = compare(suite.baseline(suite.all_correct()), "--format", "json")

    gate = json.loads(result.stdout)
    assert result.exit_code == 2
    assert gate["status"] == "critical"
    assert gate["baseline"]["model"] == "baseline-model"
    assert gate["candidate"]["model"] == "qwen2.5:7b"
    assert gate["metrics"]["accuracy"] == 0.25
    assert gate["metrics"]["accuracy_by_category"]["billing"] == 0.0
    comparison = gate["comparison"]
    assert (comparison["baseline_accuracy"], comparison["candidate_accuracy"]) == (1.0, 0.25)
    assert comparison["delta_per_category"] == {"billing": -1.0, "technical": -1.0, "account": -1.0, "general": 0.0}
    assert {"case_id": "billing-001", "expected": "billing", "baseline": "billing", "candidate": "general"} in comparison[
        "regressions"
    ]
    assert len(comparison["regressions"]) == 3
    assert comparison["improvements"] == []
    assert gate["saved"] is False


def test_under_format_json_the_console_alert_goes_to_stderr(suite, ollama, compare):
    _classify_every_case_as_general(suite, ollama)

    result = compare(suite.baseline(suite.all_correct()), "--format", "json")

    assert json.loads(result.stdout)["alert"] == {"destination": "console", "delivered": True, "error": None}
    assert "Regression gate: CRITICAL" in result.stderr


def test_a_failed_slack_alert_is_reported_in_the_json(suite, ollama, http, compare, monkeypatch):
    monkeypatch.setenv("SLACK__WEBHOOK_URL", WEBHOOK)
    http.slack_webhook(WEBHOOK, status=500)
    _classify_every_case_as_general(suite, ollama)

    result = compare(suite.baseline(suite.all_correct()), "--format", "json")

    assert json.loads(result.stdout)["alert"] == {"destination": "slack", "delivered": False, "error": "Slack answered HTTP 500"}


def test_a_passing_gate_sends_no_alert(suite, ollama, compare):
    for case in suite.cases:
        ollama.classifies(case.email, case.expected_category)

    result = compare(suite.baseline(suite.all_correct()), "--format", "json")

    gate = json.loads(result.stdout)
    assert result.exit_code == 0
    assert (gate["status"], gate["alert"]) == ("ok", None)
