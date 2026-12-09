"""Settings end to end: .env and the environment shape every client, and bad values stop the CLI."""

from pathlib import Path


def _compare_against_a_matching_baseline(run_cli, suite, ollama):
    for case in suite.cases:
        ollama.classifies(case.email, case.expected_category)
    baseline = suite.baseline(suite.all_correct())
    return run_cli(
        "compare-baseline",
        "--baseline",
        str(baseline),
        "--prompt",
        str(suite.prompt),
        "--dataset",
        str(suite.dataset),
        "--no-report",
    )


def test_the_ollama_host_in_dotenv_receives_the_requests(suite, http, run_cli, monkeypatch):
    monkeypatch.delenv("LLM__OLLAMA_HOST")
    Path(".env").write_text("LLM__OLLAMA_HOST=http://ollama.from-dotenv:11434\n")

    result = _compare_against_a_matching_baseline(run_cli, suite, http.ollama("http://ollama.from-dotenv:11434"))

    assert result.exit_code == 0


def test_a_host_without_a_scheme_is_reached_over_http(suite, http, run_cli, monkeypatch):
    monkeypatch.setenv("LLM__OLLAMA_HOST", "ollama.bare:11434")

    result = _compare_against_a_matching_baseline(run_cli, suite, http.ollama("http://ollama.bare:11434"))

    assert result.exit_code == 0


def test_invalid_settings_stop_the_cli_before_any_call_and_name_the_variable(suite, run_cli, monkeypatch):
    monkeypatch.setenv("LLM__TIMEOUT_SECONDS", "-1")

    result = run_cli("compare-baseline", "--baseline", "baseline.json", "--prompt", str(suite.prompt))

    assert result.exit_code == 2
    assert "LLM__TIMEOUT_SECONDS: Input should be greater than 0" in result.stderr


def test_an_invalid_webhook_is_rejected_without_echoing_it(run_cli, monkeypatch):
    monkeypatch.setenv("SLACK__WEBHOOK_URL", "hooks.slack.test/secret-token")

    result = run_cli("history")

    assert result.exit_code == 2
    assert "SLACK__WEBHOOK_URL" in result.stderr
    assert "secret-token" not in result.stderr
