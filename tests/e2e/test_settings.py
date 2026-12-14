"""Settings end to end: .env and the environment shape every client, and bad values stop the CLI."""

from pathlib import Path

import pytest


def _compare_against_a_matching_baseline(suite, ollama, compare):
    for case in suite.cases:
        ollama.classifies(case.email, case.expected_category)
    return compare(suite.baseline(suite.all_correct()))


def test_the_ollama_host_in_dotenv_receives_the_requests(suite, http, compare, monkeypatch):
    monkeypatch.delenv("LLM__OLLAMA_HOST")
    Path(".env").write_text("LLM__OLLAMA_HOST=http://ollama.from-dotenv:11434\n")

    result = _compare_against_a_matching_baseline(suite, http.ollama("http://ollama.from-dotenv:11434"), compare)

    assert result.exit_code == 0


def test_a_host_without_a_scheme_is_reached_over_http(suite, http, compare, monkeypatch):
    monkeypatch.setenv("LLM__OLLAMA_HOST", "ollama.bare:11434")

    result = _compare_against_a_matching_baseline(suite, http.ollama("http://ollama.bare:11434"), compare)

    assert result.exit_code == 0


def test_invalid_settings_stop_the_cli_before_any_call_and_name_the_variable(suite, run_cli, monkeypatch):
    monkeypatch.setenv("LLM__TIMEOUT_SECONDS", "-1")

    result = run_cli("compare-baseline", "--baseline", "baseline.json", "--prompt", str(suite.prompt))

    assert result.exit_code == 1
    assert "LLM__TIMEOUT_SECONDS: Input should be greater than 0" in result.stderr


def test_an_invalid_webhook_is_rejected_without_echoing_it(run_cli, monkeypatch):
    monkeypatch.setenv("SLACK__WEBHOOK_URL", "hooks.slack.test/secret-token")

    result = run_cli("history")

    assert result.exit_code == 1
    assert "SLACK__WEBHOOK_URL" in result.stderr
    assert "secret-token" not in result.stderr


# Text that isn't JSON fails as JSON; a JSON value that isn't an object fails as the group
@pytest.mark.parametrize("value", ["postgres", "5"], ids=["not JSON", "a JSON number"])
def test_a_variable_named_after_a_whole_group_is_rejected_with_a_message(run_cli, monkeypatch, value):
    monkeypatch.setenv("DB", value)

    result = run_cli("history")

    assert result.exit_code == 1
    assert "Invalid settings" in result.stderr
    assert "DB" in result.stderr


def test_a_renamed_variable_still_in_dotenv_draws_a_warning_naming_its_new_name(suite, ollama, compare):
    Path(".env").write_text("OLLAMA_MODEL=llama3\n")

    result = _compare_against_a_matching_baseline(suite, ollama, compare)

    assert result.exit_code == 0
    assert "OLLAMA_MODEL is no longer read: set LLM__MODEL instead" in result.stderr


@pytest.mark.parametrize(
    "url",
    ["mysql://detector@db.test/history", "postgresql+asyncpg://detector@db.test/history", "sqlite+pysqlcipher:///eval.db"],
)
def test_a_db_url_without_an_installed_driver_is_rejected(run_cli, monkeypatch, url):
    monkeypatch.setenv("DB__URL", url)

    result = run_cli("history")

    assert result.exit_code == 1
    assert "DB__URL" in result.stderr


def test_a_db_url_that_is_a_bare_path_is_rejected_with_an_example_url(run_cli, monkeypatch):
    monkeypatch.setenv("DB__URL", "results/eval.db")

    result = run_cli("history")

    assert result.exit_code == 1
    assert "DB__URL" in result.stderr
    assert "such as sqlite:///results/eval.db" in result.stderr
