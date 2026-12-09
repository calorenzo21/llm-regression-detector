"""compare-baseline end to end: the CI gate against a fake Ollama at the HTTP edge."""

WEBHOOK = "https://hooks.slack.test/services/T000/B000/XXXX"


def _classify_every_case_as_general(suite, ollama):
    for case in suite.cases:
        ollama.classifies(case.email, "general")


def test_a_candidate_run_that_matches_the_baseline_passes_the_gate(suite, ollama, compare):
    for case in suite.cases:
        ollama.classifies(case.email, case.expected_category)

    result = compare(suite.baseline(suite.all_correct()))

    assert result.exit_code == 0
    assert "ESTADO: ✅ OK" in result.stdout


def test_a_critical_regression_blocks_the_gate_and_alerts_slack(suite, ollama, http, compare, monkeypatch):
    monkeypatch.setenv("SLACK__WEBHOOK_URL", WEBHOOK)
    slack = http.slack_webhook(WEBHOOK)
    _classify_every_case_as_general(suite, ollama)

    result = compare(suite.baseline(suite.all_correct()))

    assert result.exit_code == 2
    assert len(slack.messages) == 1
    assert "CRITICAL" in slack.messages[0]


def test_without_a_webhook_the_alert_is_printed_to_the_console(suite, ollama, compare):
    _classify_every_case_as_general(suite, ollama)

    result = compare(suite.baseline(suite.all_correct()))

    assert "Eval de regresión — CRITICAL" in result.stdout


def test_a_failed_slack_alert_is_reported_without_changing_the_gate_result(suite, ollama, http, compare, monkeypatch):
    monkeypatch.setenv("SLACK__WEBHOOK_URL", WEBHOOK)
    http.slack_webhook(WEBHOOK, status=500)
    _classify_every_case_as_general(suite, ollama)

    result = compare(suite.baseline(suite.all_correct()))

    assert result.exit_code == 2
    assert "No se pudo enviar la alerta a Slack (Slack answered HTTP 500)" in result.stdout
