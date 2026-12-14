"""What the CLI does when Ollama fails, stalls or answers outside the requested schema."""

import httpx


def test_an_unreachable_ollama_stops_the_run_with_a_message_naming_the_host(suite, ollama, compare):
    ollama.fails_classification(suite.cases[0].email, httpx.ConnectError("Connection refused"))

    result = compare(suite.baseline(suite.all_correct()))

    assert result.exit_code == 1
    assert "Could not reach Ollama at http://ollama.test:11434/: ConnectError Connection refused" in result.stderr


def test_a_model_ollama_refuses_stops_the_run_with_ollamas_reason(suite, ollama, compare):
    ollama.refuses_classification(suite.cases[0].email, 404, 'model "qwen2.5:7b" not found, try pulling it first')

    result = compare(suite.baseline(suite.all_correct()))

    assert result.exit_code == 1
    assert 'answered HTTP 404: model "qwen2.5:7b" not found, try pulling it first' in result.stderr


def test_a_classification_outside_the_schema_stops_the_run(suite, ollama, compare):
    ollama.answers_classification(suite.cases[0].email, '{"category": "refunds", "summary": "Wants money back."}')

    result = compare(suite.baseline(suite.all_correct()))

    assert result.exit_code == 1
    assert "answered outside the ClassifierOutput schema" in result.stderr


def test_a_classification_slower_than_the_llm_timeout_stops_the_run(suite, ollama, compare, monkeypatch):
    monkeypatch.setenv("LLM__TIMEOUT_SECONDS", "0.05")
    ollama.classifies(suite.cases[0].email, suite.cases[0].expected_category, after_seconds=1)

    result = compare(suite.baseline(suite.all_correct()))

    assert result.exit_code == 1
    assert "Ollama at http://ollama.test:11434/ did not answer within 0.05s" in result.stderr


def test_a_page_that_is_not_a_chat_response_stops_the_run_naming_the_host(suite, ollama, compare):
    ollama.answers_classification_as_a_proxy(suite.cases[0].email, 200, "<html><body>Sign in to continue</body></html>")

    result = compare(suite.baseline(suite.all_correct()))

    assert result.exit_code == 1
    assert "Ollama at http://ollama.test:11434/ sent something other than a chat response" in result.stderr


def test_an_http_error_without_ollamas_reason_stops_the_run_with_the_response_text(suite, ollama, compare):
    ollama.answers_classification_as_a_proxy(suite.cases[0].email, 502, "Bad Gateway")

    result = compare(suite.baseline(suite.all_correct()))

    assert result.exit_code == 1
    assert "Ollama at http://ollama.test:11434/ answered HTTP 502: Bad Gateway" in result.stderr
