"""gate on a Variant whose provider is anthropic, with a fake Messages API at the HTTP edge.

Exit codes: 0 ok or warning, 2 usage error, 4 infrastructure error: no answer, or one the model didn't finish.
An answer outside the schema, or a refusal, is an invalid vote.
"""

import json

import httpx2
import pytest

from .conftest import ANTHROPIC_API_KEY, classify, variant_yaml

CLAUDE_MODEL = "claude-haiku-5-5"
FEW_SHOT = {"email": "My invoice is wrong.", "category": "billing", "summary": "A wrong invoice."}


@pytest.fixture
def on_anthropic(email_triage):
    """The email-triage Suite with its Variant on Anthropic, which takes no sampling parameter, and a few-shot prompt."""
    (email_triage.directory / "prompts" / "classifier_v1.yaml").write_text(
        json.dumps(
            {"version": 1, "timestamp": "2026-01-01T00:00:00Z", "system_prompt": "Classify the email.", "few_shots": [FEW_SHOT]}
        )
    )
    (email_triage.directory / "variant.yaml").write_text(variant_yaml(CLAUDE_MODEL, temperature=None, provider="anthropic"))
    return email_triage


def test_a_variant_on_anthropic_passes_against_a_matching_baseline(on_anthropic, anthropic, gate):
    on_anthropic.baseline()
    classify(on_anthropic, anthropic)

    result = gate()

    assert result.exit_code == 0
    assert "Gate status: OK" in result.stdout


def test_the_variants_model_and_the_suites_prompt_reach_anthropic(on_anthropic, anthropic, gate):
    on_anthropic.baseline()
    classify(on_anthropic, anthropic)

    gate()

    assert {request["model"] for request in anthropic.requests} == {CLAUDE_MODEL}
    assert {request["system"] for request in anthropic.requests} == {"Classify the email."}
    assert anthropic.requests[0]["messages"] == [
        {"role": "user", "content": FEW_SHOT["email"]},
        {
            "role": "assistant",
            "content": json.dumps({"category": "billing", "summary": "A wrong invoice."}, separators=(",", ":")),
        },
        {"role": "user", "content": on_anthropic.cases[0].email},
    ]


def test_the_usage_anthropic_reports_makes_the_candidate_runs_footprint(on_anthropic, anthropic, gate):
    (on_anthropic.directory / "variant.yaml").write_text(
        variant_yaml(CLAUDE_MODEL, temperature=None, price=(0.10, 0.50), provider="anthropic")
    )
    on_anthropic.baseline()
    classify(on_anthropic, anthropic)

    document = json.loads(gate("--format", "json").stdout)

    # 8 cases, 3 repeats each: 24 calls of 140 input and 45 output tokens, at $0.10 and $0.50 per million
    assert document["candidate"]["footprint"]["total_tokens"] == 4440
    assert document["candidate"]["footprint"]["estimated_cost_usd"] == pytest.approx(0.000876)


def test_a_classification_outside_the_schema_is_an_invalid_vote_that_keeps_its_usage(on_anthropic, anthropic, gate):
    classify(on_anthropic, anthropic)
    anthropic.answers_classification(on_anthropic.cases[0].email, '{"category": "refunds", "summary": "Wants money back."}')

    result = gate("--format", "json")

    document = json.loads(result.stdout)
    assert document["invalid_votes"] == [{"case_id": "billing-001", "expected": "billing", "votes": [None, None, None]}]
    # 24 calls of 140 input and 45 output tokens, the invalid ones too
    assert document["candidate"]["footprint"]["total_tokens"] == 4440
    assert f"{CLAUDE_MODEL} answered outside the ClassifierOutput schema" in result.stderr


def test_a_refusal_is_an_invalid_vote(on_anthropic, anthropic, gate):
    classify(on_anthropic, anthropic)
    anthropic.answers_classification(on_anthropic.cases[0].email, "", stop_reason="refusal")

    result = gate("--format", "json")

    assert json.loads(result.stdout)["invalid_votes"] == [
        {"case_id": "billing-001", "expected": "billing", "votes": [None, None, None]}
    ]
    assert f"Case billing-001 voted for no category: {CLAUDE_MODEL} refused to answer" in result.stderr


# --- 2: usage error ----------------------------------------------------------


def test_without_an_api_key_a_variant_on_anthropic_is_a_usage_error_before_any_call(on_anthropic, gate):
    # No Messages API is scripted, so any call to Anthropic fails the test
    on_anthropic.baseline()

    result = gate()

    assert result.exit_code == 2
    assert "needs an API key: set LLM__ANTHROPIC_API_KEY" in result.stderr


def test_a_temperature_on_anthropic_is_a_usage_error_before_any_call(on_anthropic, anthropic, gate):
    (on_anthropic.directory / "variant.yaml").write_text(variant_yaml(CLAUDE_MODEL, temperature=0, provider="anthropic"))

    result = gate()

    assert result.exit_code == 2
    assert "variant.yaml is malformed" in result.stderr
    assert "anthropic takes no temperature" in result.stderr


# --- 4: no answer, or one the model didn't finish ----------------------------


@pytest.fixture
def gate_without_history(on_anthropic, anthropic, run_cli):
    """gate email-triage without Run history, every case answered right: each test breaks the first, which stops the Run."""
    classify(on_anthropic, anthropic)
    return lambda: run_cli("gate", "email-triage", "--no-history")


def test_an_answer_cut_off_at_the_adapters_max_tokens_stops_the_run_naming_it(on_anthropic, anthropic, gate_without_history):
    # A configuration limit, not the Variant's quality: as votes, every cut-off answer would fail its case
    anthropic.answers_classification(on_anthropic.cases[0].email, '{"category": "billing", "summ', stop_reason="max_tokens")

    result = gate_without_history()

    assert result.exit_code == 4
    assert f"{CLAUDE_MODEL} ran out of its 16000 output tokens (MAX_TOKENS) before it finished its answer" in result.stderr


@pytest.mark.parametrize("stop_reason", ["pause_turn", "tool_use"])
def test_an_answer_the_model_paused_stops_the_run_naming_why(on_anthropic, anthropic, gate_without_history, stop_reason):
    anthropic.answers_classification(on_anthropic.cases[0].email, "", stop_reason=stop_reason)

    result = gate_without_history()

    assert result.exit_code == 4
    assert f"{CLAUDE_MODEL} did not finish its answer: stop_reason {stop_reason}" in result.stderr


@pytest.mark.parametrize(
    ("status", "error_type", "message"),
    [
        (404, "not_found_error", f"model: {CLAUDE_MODEL}"),
        (429, "rate_limit_error", "Number of request tokens has exceeded your per-minute rate limit"),
        (529, "overloaded_error", "Overloaded"),
    ],
    ids=["unknown model", "rate limited", "overloaded"],
)
def test_an_api_error_stops_the_run_with_anthropics_reason(
    on_anthropic, anthropic, gate_without_history, status, error_type, message
):
    anthropic.refuses_classification(on_anthropic.cases[0].email, status, error_type, message)

    result = gate_without_history()

    assert result.exit_code == 4
    assert f"Anthropic answered HTTP {status} ({error_type}): {message}" in result.stderr


def test_a_rejected_api_key_stops_the_run_without_ever_printing_it(on_anthropic, http, run_cli, monkeypatch):
    http.anthropic(api_key="sk-ant-api03-the-accepted-key")
    monkeypatch.setenv("LLM__ANTHROPIC_API_KEY", ANTHROPIC_API_KEY)

    result = run_cli("gate", "email-triage", "--no-history", "--verbose")

    assert result.exit_code == 4
    assert "Anthropic answered HTTP 401 (authentication_error): invalid x-api-key" in result.stderr
    assert ANTHROPIC_API_KEY not in result.stdout + result.stderr


def test_an_unreachable_anthropic_stops_the_run(on_anthropic, anthropic, gate_without_history):
    anthropic.fails_classification(on_anthropic.cases[0].email, httpx2.ConnectError("Connection refused"))

    result = gate_without_history()

    assert result.exit_code == 4
    assert "Could not reach Anthropic at https://api.anthropic.com: ConnectError Connection refused" in result.stderr


def test_a_classification_slower_than_the_llm_timeout_stops_the_run(on_anthropic, anthropic, gate_without_history, monkeypatch):
    monkeypatch.setenv("LLM__TIMEOUT_SECONDS", "0.05")
    anthropic.classifies(on_anthropic.cases[0].email, on_anthropic.cases[0].expected_category, after_seconds=1)

    result = gate_without_history()

    assert result.exit_code == 4
    assert "Anthropic did not answer within 0.05s" in result.stderr


def test_an_http_error_without_anthropics_reason_stops_the_run_with_the_response_text(
    on_anthropic, anthropic, gate_without_history
):
    anthropic.answers_classification_as_a_proxy(on_anthropic.cases[0].email, 502, "Bad Gateway")

    result = gate_without_history()

    assert result.exit_code == 4
    assert "Anthropic answered HTTP 502: Bad Gateway" in result.stderr


def test_a_page_that_is_not_a_message_stops_the_run(on_anthropic, anthropic, gate_without_history):
    anthropic.answers_classification_as_a_proxy(on_anthropic.cases[0].email, 200, "<html><body>Sign in to continue</body></html>")

    result = gate_without_history()

    assert result.exit_code == 4
    assert "Anthropic sent something other than a Messages API response" in result.stderr
