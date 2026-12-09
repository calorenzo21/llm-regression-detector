"""What the CLI does when Ollama fails or answers outside the requested schema."""

import httpx


def _compare(run_cli, suite):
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


def test_an_unreachable_ollama_stops_the_run_with_a_message_naming_the_host(suite, ollama, run_cli):
    ollama.fails_classification(suite.cases[0].email, httpx.ConnectError("Connection refused"))

    result = _compare(run_cli, suite)

    assert result.exit_code == 1
    assert "Could not reach Ollama at http://ollama.test:11434/: ConnectError Connection refused" in result.stderr


def test_a_model_ollama_refuses_stops_the_run_with_ollamas_reason(suite, ollama, run_cli):
    ollama.refuses_classification(suite.cases[0].email, 404, 'model "qwen2.5:7b" not found, try pulling it first')

    result = _compare(run_cli, suite)

    assert result.exit_code == 1
    assert 'answered HTTP 404: model "qwen2.5:7b" not found, try pulling it first' in result.stderr


def test_a_classification_outside_the_schema_stops_the_run(suite, ollama, run_cli):
    ollama.answers_classification(suite.cases[0].email, '{"category": "refunds", "summary": "Wants money back."}')

    result = _compare(run_cli, suite)

    assert result.exit_code == 1
    assert "answered outside the ClassifierOutput schema" in result.stderr
