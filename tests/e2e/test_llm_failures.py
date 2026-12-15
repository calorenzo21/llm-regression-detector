"""What gate does when Ollama fails, stalls or answers outside the requested schema: exit 4, with no gate decision."""

import httpx2
import pytest

from .conftest import classify


@pytest.fixture
def gate_without_history(email_triage, ollama, run_cli):
    """gate email-triage without Run history, every case answered right: each test breaks the first, which stops the Run."""
    classify(email_triage, ollama)
    return lambda: run_cli("gate", "email-triage", "--no-history")


def test_an_unreachable_ollama_stops_the_run_with_a_message_naming_the_host(email_triage, ollama, gate_without_history):
    ollama.fails_classification(email_triage.cases[0].email, httpx2.ConnectError("Connection refused"))

    result = gate_without_history()

    assert result.exit_code == 4
    assert "Could not reach Ollama at http://ollama.test:11434/: ConnectError Connection refused" in result.stderr


def test_a_model_ollama_refuses_stops_the_run_with_ollamas_reason(email_triage, ollama, gate_without_history):
    ollama.refuses_classification(email_triage.cases[0].email, 404, 'model "qwen2.5:7b" not found, try pulling it first')

    result = gate_without_history()

    assert result.exit_code == 4
    assert 'answered HTTP 404: model "qwen2.5:7b" not found, try pulling it first' in result.stderr


def test_a_classification_outside_the_schema_stops_the_run(email_triage, ollama, gate_without_history):
    ollama.answers_classification(email_triage.cases[0].email, '{"category": "refunds", "summary": "Wants money back."}')

    result = gate_without_history()

    assert result.exit_code == 4
    assert "answered outside the ClassifierOutput schema" in result.stderr


def test_a_classification_slower_than_the_llm_timeout_stops_the_run(email_triage, ollama, gate_without_history, monkeypatch):
    monkeypatch.setenv("LLM__TIMEOUT_SECONDS", "0.05")
    ollama.classifies(email_triage.cases[0].email, email_triage.cases[0].expected_category, after_seconds=1)

    result = gate_without_history()

    assert result.exit_code == 4
    assert "Ollama at http://ollama.test:11434/ did not answer within 0.05s" in result.stderr


def test_a_page_that_is_not_a_chat_response_stops_the_run_naming_the_host(email_triage, ollama, gate_without_history):
    ollama.answers_classification_as_a_proxy(email_triage.cases[0].email, 200, "<html><body>Sign in to continue</body></html>")

    result = gate_without_history()

    assert result.exit_code == 4
    assert "Ollama at http://ollama.test:11434/ sent something other than a chat response" in result.stderr


def test_an_http_error_without_ollamas_reason_stops_the_run_with_the_response_text(email_triage, ollama, gate_without_history):
    ollama.answers_classification_as_a_proxy(email_triage.cases[0].email, 502, "Bad Gateway")

    result = gate_without_history()

    assert result.exit_code == 4
    assert "Ollama at http://ollama.test:11434/ answered HTTP 502: Bad Gateway" in result.stderr
