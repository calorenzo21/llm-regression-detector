"""gate retries a call that failed for a reason that may pass, on either provider, waiting as the settings and the
provider's Retry-After say. The fake clock records each wait instead of sleeping."""

import re
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime

import pytest

from .conftest import ANTHROPIC_API_KEY, OLLAMA_HOST, classify, variant_yaml


@pytest.fixture(params=["ollama", "anthropic"])
def provider(request, email_triage, http, monkeypatch):
    """The provider email-triage's Variant runs on, every case answered right, against a matching Baseline."""
    if request.param == "anthropic":
        monkeypatch.setenv("LLM__ANTHROPIC_API_KEY", ANTHROPIC_API_KEY)
        (email_triage.directory / "variant.yaml").write_text(
            variant_yaml("claude-haiku-5-5", temperature=None, provider="anthropic")
        )
        fake = http.anthropic(ANTHROPIC_API_KEY)
    else:
        fake = http.ollama(OLLAMA_HOST)
    email_triage.baseline()
    classify(email_triage, fake)
    return fake


def test_a_rate_limited_call_waits_as_retry_after_says_and_is_retried(email_triage, provider, gate, clock):
    email = email_triage.cases[0].email
    provider.rate_limits(email, retry_after="7")

    result = gate()

    assert result.exit_code == 0
    assert "Gate status: OK" in result.stdout
    assert clock.waits == [7.0]
    # The rate-limited call, then the case's 3 repeats
    assert provider.calls(email) == 4


def test_a_call_slower_than_the_llm_timeout_is_retried(email_triage, provider, gate, monkeypatch):
    monkeypatch.setenv("LLM__TIMEOUT_SECONDS", "0.05")
    email = email_triage.cases[0].email
    provider.stalls(email, seconds=1)

    result = gate()

    assert result.exit_code == 0
    assert provider.calls(email) == 4


def test_a_dropped_connection_is_retried(email_triage, provider, gate):
    email = email_triage.cases[0].email
    provider.drops_connection(email)

    result = gate()

    assert result.exit_code == 0
    assert provider.calls(email) == 4


def test_a_server_error_is_retried_with_a_doubling_backoff_until_the_retries_run_out(
    email_triage, provider, gate, clock, monkeypatch
):
    monkeypatch.setenv("LLM__MAX_RETRIES", "2")
    monkeypatch.setenv("LLM__RETRY_BASE_DELAY_SECONDS", "1")
    email = email_triage.cases[0].email
    provider.fails_with(email, 503)

    result = gate()

    assert result.exit_code == 4
    assert re.search(r"answered HTTP 503.*scripted HTTP 503 \(gave up after 2 retries\)", result.stderr)
    assert provider.calls(email) == 3
    # Between half and all of 1s, then of 2s: the random half keeps calls that failed together from retrying together
    first, second = clock.waits
    assert 0.5 <= first <= 1
    assert 1 <= second <= 2


def test_calls_that_fail_together_wait_different_times(email_triage, provider, gate, clock, monkeypatch):
    monkeypatch.setenv("LLM__RETRY_BASE_DELAY_SECONDS", "1")
    for case in email_triage.cases[:2]:
        provider.fails_with(case.email, 503, times=1)

    gate()

    # Each waits between half and all of 1s, at random, so they don't retry together
    assert len(set(clock.waits)) == 2


def test_each_retry_is_logged_with_its_wait(email_triage, provider, gate):
    email = email_triage.cases[0].email
    provider.rate_limits(email, retry_after="7")

    result = gate()

    assert re.search(r"WARNING: .*answered HTTP 429.*\. Retry 1 of 3 in 7\.0s\.", result.stderr)


def test_the_backoff_never_waits_longer_than_the_cap(email_triage, provider, gate, clock, monkeypatch):
    monkeypatch.setenv("LLM__RETRY_BASE_DELAY_SECONDS", "10")
    monkeypatch.setenv("LLM__RETRY_MAX_DELAY_SECONDS", "12")
    provider.fails_with(email_triage.cases[0].email, 503, times=3)

    gate()

    # 10s, then 20s and 40s capped at 12s, each between half and all of it
    assert [6 <= wait <= 12 for wait in clock.waits[1:]] == [True, True]


def test_a_retry_after_longer_than_the_cap_stops_the_retries_at_once(email_triage, provider, gate, clock, monkeypatch):
    monkeypatch.setenv("LLM__RETRY_MAX_DELAY_SECONDS", "30")
    email = email_triage.cases[0].email
    provider.rate_limits(email, retry_after="3600")

    result = gate()

    assert result.exit_code == 4
    assert "asked to wait 3600s before retrying, longer than LLM__RETRY_MAX_DELAY_SECONDS (30s)" in result.stderr
    assert provider.calls(email) == 1
    assert clock.waits == []


def test_a_retry_after_given_as_a_date_waits_until_then(email_triage, provider, gate, clock):
    provider.rate_limits(
        email_triage.cases[0].email, retry_after=format_datetime(datetime.now(UTC) + timedelta(seconds=20), usegmt=True)
    )

    result = gate()

    assert result.exit_code == 0
    # An HTTP date has whole seconds, and some time passes before the wait starts
    assert 18 <= clock.waits[0] <= 20


def test_an_error_that_would_not_pass_is_not_retried(email_triage, provider, gate, clock):
    email = email_triage.cases[0].email
    provider.fails_with(email, 404)

    result = gate()

    assert result.exit_code == 4
    assert provider.calls(email) == 1
    assert clock.waits == []


def test_a_retry_after_that_does_not_parse_leaves_the_backoff(email_triage, provider, gate, clock, monkeypatch):
    monkeypatch.setenv("LLM__RETRY_BASE_DELAY_SECONDS", "1")
    provider.rate_limits(email_triage.cases[0].email, retry_after="soon")

    result = gate()

    assert result.exit_code == 0
    assert 0.5 <= clock.waits[0] <= 1


def test_no_retries_makes_each_call_once(email_triage, provider, gate, clock, monkeypatch):
    monkeypatch.setenv("LLM__MAX_RETRIES", "0")
    email = email_triage.cases[0].email
    provider.fails_with(email, 503)

    result = gate()

    assert result.exit_code == 4
    assert "gave up" not in result.stderr
    assert provider.calls(email) == 1
    assert clock.waits == []
