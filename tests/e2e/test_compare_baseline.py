"""compare-baseline end to end: the CI gate against a fake Ollama at the HTTP edge."""


def test_a_candidate_run_that_matches_the_baseline_passes_the_gate(suite, ollama, run_cli):
    for case in suite.cases:
        ollama.classifies(case.email, case.expected_category)
    baseline = suite.baseline(suite.all_correct())

    result = run_cli(
        "compare-baseline",
        "--baseline",
        str(baseline),
        "--prompt",
        str(suite.prompt),
        "--dataset",
        str(suite.dataset),
        "--no-report",
    )

    assert result.exit_code == 0
    assert "ESTADO: ✅ OK" in result.stdout


def _compare(run_cli, suite, baseline, *extra):
    return run_cli(
        "compare-baseline",
        "--baseline",
        str(baseline),
        "--prompt",
        str(suite.prompt),
        "--dataset",
        str(suite.dataset),
        "--no-report",
        *extra,
    )


def test_a_critical_regression_blocks_the_gate_and_alerts_slack(suite, ollama, http, run_cli, monkeypatch):
    webhook = "https://hooks.slack.test/services/T000/B000/XXXX"
    monkeypatch.setenv("SLACK__WEBHOOK_URL", webhook)
    slack = http.slack_webhook(webhook)
    for case in suite.cases:
        ollama.classifies(case.email, "general")
    baseline = suite.baseline(suite.all_correct())

    result = _compare(run_cli, suite, baseline)

    assert result.exit_code == 2
    assert len(slack.messages) == 1
    assert "CRITICAL" in slack.messages[0]


def test_without_a_webhook_the_alert_is_printed_to_the_console(suite, ollama, run_cli):
    for case in suite.cases:
        ollama.classifies(case.email, "general")
    baseline = suite.baseline(suite.all_correct())

    result = _compare(run_cli, suite, baseline)

    assert "Eval de regresión — CRITICAL" in result.stdout


def test_a_failed_slack_alert_is_reported_without_changing_the_gate_result(suite, ollama, http, run_cli, monkeypatch):
    webhook = "https://hooks.slack.test/services/T000/B000/XXXX"
    monkeypatch.setenv("SLACK__WEBHOOK_URL", webhook)
    http.slack_webhook(webhook, status=500)
    for case in suite.cases:
        ollama.classifies(case.email, "general")
    baseline = suite.baseline(suite.all_correct())

    result = _compare(run_cli, suite, baseline)

    assert result.exit_code == 2
    assert "No se pudo enviar la alerta a Slack (Slack answered HTTP 500)" in result.stdout
