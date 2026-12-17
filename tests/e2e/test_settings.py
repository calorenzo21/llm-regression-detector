"""Settings end to end: .env and the environment shape every client, and bad values stop the CLI."""

from pathlib import Path

import pytest

from .conftest import classify


def _gate_against_a_matching_baseline(email_triage, ollama, run_cli):
    email_triage.baseline()
    classify(email_triage, ollama)
    return run_cli("gate", "email-triage", "--no-history")


def test_the_ollama_host_in_dotenv_receives_the_requests(email_triage, http, run_cli, monkeypatch):
    monkeypatch.delenv("LLM__OLLAMA_HOST")
    Path(".env").write_text("LLM__OLLAMA_HOST=http://ollama.from-dotenv:11434\n")

    result = _gate_against_a_matching_baseline(email_triage, http.ollama("http://ollama.from-dotenv:11434"), run_cli)

    assert result.exit_code == 0


def test_a_host_without_a_scheme_is_reached_over_http(email_triage, http, run_cli, monkeypatch):
    monkeypatch.setenv("LLM__OLLAMA_HOST", "ollama.bare:11434")

    result = _gate_against_a_matching_baseline(email_triage, http.ollama("http://ollama.bare:11434"), run_cli)

    assert result.exit_code == 0


def test_invalid_settings_stop_the_cli_before_any_call_and_name_the_variable(email_triage, run_cli, monkeypatch):
    # No case is scripted, so any call to the LLM fails the test
    monkeypatch.setenv("LLM__TIMEOUT_SECONDS", "-1")

    result = run_cli("gate", "email-triage", "--no-history")

    assert result.exit_code == 2
    assert "LLM__TIMEOUT_SECONDS: Input should be greater than 0" in result.stderr


def test_an_invalid_webhook_is_rejected_without_echoing_it(run_cli, monkeypatch):
    monkeypatch.setenv("SLACK__WEBHOOK_URL", "hooks.slack.test/secret-token")

    result = run_cli("history")

    assert result.exit_code == 1
    assert "SLACK__WEBHOOK_URL" in result.stderr
    assert "secret-token" not in result.stderr


# A group's variable must hold the group as a JSON object; neither of these does
@pytest.mark.parametrize("value", ["postgres", "5"], ids=["not JSON", "a JSON number"])
def test_a_variable_named_after_a_whole_group_is_rejected_with_a_message(run_cli, monkeypatch, value):
    monkeypatch.setenv("DB", value)

    result = run_cli("history")

    assert result.exit_code == 1
    assert "Invalid settings" in result.stderr
    assert "DB" in result.stderr


def test_a_renamed_variable_still_in_dotenv_draws_a_warning_naming_its_new_name(email_triage, ollama, run_cli):
    Path(".env").write_text("SLACK_WEBHOOK_URL=https://hooks.slack.test/old\n")

    result = _gate_against_a_matching_baseline(email_triage, ollama, run_cli)

    assert result.exit_code == 0
    assert "SLACK_WEBHOOK_URL is no longer read: set SLACK__WEBHOOK_URL instead." in result.stderr


@pytest.mark.parametrize("variable", ["OLLAMA_MODEL", "LLM__MODEL", "JUDGE_MODEL", "JUDGE__MODEL"])
def test_a_variable_that_named_a_model_draws_a_warning_that_the_suite_declares_it(email_triage, ollama, run_cli, variable):
    Path(".env").write_text(f"{variable}=llama3\n")

    result = _gate_against_a_matching_baseline(email_triage, ollama, run_cli)

    assert result.exit_code == 0
    assert (
        f"{variable} is no longer read: a Suite declares its Variant's model in variant.yaml, "
        "and its Judge's provider and model in suite.yaml."
    ) in result.stderr


@pytest.mark.parametrize("variable", ["DRIFT_WINDOW", "DRIFT_THRESHOLD"])
def test_a_variable_of_the_moving_average_drift_draws_a_warning_that_the_suite_declares_promotion_drift(
    email_triage, ollama, run_cli, variable
):
    Path(".env").write_text(f"{variable}=5\n")

    result = _gate_against_a_matching_baseline(email_triage, ollama, run_cli)

    assert result.exit_code == 0
    assert (
        f"{variable} is no longer read: a Suite declares the window and the threshold of its Promotion drift "
        "in suite.yaml, under promotion_drift."
    ) in result.stderr


def test_an_invalid_judge_concurrency_stops_the_cli_before_any_call(email_triage, run_cli, monkeypatch):
    monkeypatch.setenv("JUDGE__CONCURRENCY", "0")

    result = run_cli("gate", "email-triage", "--no-history")

    assert result.exit_code == 2
    assert "JUDGE__CONCURRENCY: Input should be greater than or equal to 1" in result.stderr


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
