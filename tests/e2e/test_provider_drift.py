"""drift provider SUITE end to end: the Variant the Baseline records, run again and gated against that Baseline.

Drift never blocks: it exits 0 whatever the Gate status, 2 on a usage error and 4 on an infrastructure error.
"""

import json

import httpx2
import pytest

from .conftest import LENIENT_THRESHOLDS, SUITE_YAML, VARIANT_MODEL, classify, variant_yaml

WEBHOOK = "https://hooks.slack.test/services/T000/B000/secret-token"


@pytest.fixture
def slack(http, monkeypatch):
    """The Slack webhook the tests' settings point at."""
    monkeypatch.setenv("SLACK__WEBHOOK_URL", WEBHOOK)
    return http.slack_webhook(WEBHOOK)


@pytest.fixture
def drift(run_cli):
    """drift provider email-triage, on a migrated Run history."""
    run_cli("db", "upgrade")

    def run(*extra: str, crash_expected: bool = False):
        return run_cli("drift", "provider", "email-triage", *extra, crash_expected=crash_expected)

    return run


def test_a_run_that_regresses_alerts_slack_and_still_passes(email_triage, ollama, slack, drift):
    (email_triage.directory / "suite.yaml").write_text(SUITE_YAML + LENIENT_THRESHOLDS)
    email_triage.baseline()
    classify(email_triage, ollama, except_for={"billing-001": "technical"})

    result = drift()

    assert result.exit_code == 0
    [alert] = slack.messages
    assert alert.splitlines()[0] == "*Provider drift in Suite email-triage: Gate status WARNING*"
    assert "WARNING: 1 Regression (warning at any)" in alert


def test_a_run_that_matches_the_baseline_sends_nothing_to_slack(email_triage, ollama, slack, drift):
    email_triage.baseline()
    classify(email_triage, ollama)

    result = drift()

    assert result.exit_code == 0
    assert "Gate status: OK" in result.stdout
    assert slack.messages == []


def test_a_critical_drift_alerts_and_never_blocks(email_triage, ollama, slack, drift):
    email_triage.baseline()
    classify(email_triage, ollama, as_category="general")

    result = drift()

    assert result.exit_code == 0
    assert "Gate status: CRITICAL" in result.stdout
    [alert] = slack.messages
    assert "CRITICAL: Overall accuracy dropped 75.00 pts (critical above 8 pts)" in alert


def test_the_variant_the_baseline_records_is_evaluated_not_variant_yaml(email_triage, ollama, slack, drift):
    email_triage.baseline()
    (email_triage.directory / "variant.yaml").write_text(variant_yaml(model="model-of-an-unmerged-change"))
    classify(email_triage, ollama)

    result = drift()

    assert result.exit_code == 0
    assert {chat["model"] for chat in ollama.chats} == {VARIANT_MODEL}


def test_without_a_webhook_the_alert_goes_to_the_console(email_triage, ollama, drift):
    email_triage.baseline()
    classify(email_triage, ollama, as_category="general")

    result = drift()

    assert result.exit_code == 0
    assert "Provider drift in Suite email-triage: Gate status CRITICAL\n" in result.stdout
    assert "CRITICAL: Overall accuracy dropped 75.00 pts (critical above 8 pts)" in result.stdout


def test_under_format_json_stdout_holds_only_the_json_and_a_console_alert_goes_to_stderr(email_triage, ollama, drift):
    email_triage.baseline()
    classify(email_triage, ollama, as_category="general")

    result = drift("--format", "json")

    report = json.loads(result.stdout)
    assert result.exit_code == 0
    assert report["status"] == "critical"
    assert report["candidate"]["variant"]["model"] == VARIANT_MODEL
    assert report["alert"]["lines"][0] == "*Provider drift in Suite email-triage: Gate status CRITICAL*"
    assert "Provider drift in Suite email-triage: Gate status CRITICAL" in result.stderr


def test_under_format_json_a_run_without_drift_has_no_alert(email_triage, ollama, slack, drift):
    email_triage.baseline()
    classify(email_triage, ollama)

    report = json.loads(drift("--format", "json").stdout)

    assert report["status"] == "ok"
    assert report["alert"] is None


def test_the_run_is_recorded_in_run_history(email_triage, ollama, drift, run_cli):
    email_triage.baseline()
    classify(email_triage, ollama)

    result = drift()
    history = json.loads(run_cli("history", "--format", "json").stdout)

    assert "Run saved to Run history." in result.stdout
    assert [run["model"] for run in history["runs"]] == [VARIANT_MODEL]


def test_no_history_checks_without_run_history(email_triage, ollama, run_cli):
    email_triage.baseline()
    classify(email_triage, ollama)

    # Run history isn't even migrated: --no-history never touches it
    result = run_cli("drift", "provider", "email-triage", "--no-history")

    assert result.exit_code == 0
    assert "Run saved" not in result.stdout


# --- 2: usage error ----------------------------------------------------------


def _no_baseline(email_triage):
    pass


def _baseline_of_an_outdated_schema(email_triage):
    email_triage.baseline_from_before_repeats()


def _golden_dataset_changed_since_the_baseline(email_triage):
    email_triage.baseline()
    email_triage.add_cases(1)


def _prompt_changed_since_the_baseline(email_triage):
    email_triage.baseline()
    prompt = email_triage.directory / "prompts" / "classifier_v1.yaml"
    prompt.write_text(json.dumps({**json.loads(prompt.read_text()), "system_prompt": "Classify the email, tersely."}))


@pytest.mark.parametrize("args", [[], ["email-triage", "--format", "xml"]], ids=["no Suite", "unknown format"])
def test_bad_arguments_are_a_usage_error(run_cli, args):
    result = run_cli("drift", "provider", *args)

    assert result.exit_code == 2


# No Ollama is scripted, so any LLM call fails the test
@pytest.mark.parametrize(
    ("arrange", "message"),
    [
        (_no_baseline, "Suite email-triage has no Baseline"),
        (_baseline_of_an_outdated_schema, "has a schema this version of the gate doesn't read"),
        (_golden_dataset_changed_since_the_baseline, "the Suite version changed since the Baseline"),
        (_prompt_changed_since_the_baseline, "prompts/classifier_v1.yaml changed since the Baseline recorded its Variant"),
    ],
    ids=["no Baseline", "outdated Baseline", "Suite changed", "prompt changed"],
)
def test_a_baseline_whose_variant_cannot_run_again_is_a_usage_error_before_any_llm_call(email_triage, drift, arrange, message):
    arrange(email_triage)

    result = drift()

    assert result.exit_code == 2
    assert message in result.stderr


# --- 4: infrastructure error -------------------------------------------------


def test_an_incomplete_run_exits_4_and_alerts_nobody(email_triage, ollama, slack, drift, monkeypatch):
    monkeypatch.setenv("LLM__TIMEOUT_SECONDS", "0.05")
    email_triage.baseline()
    # Every case scored before the stop is wrong: gated, they would be drift
    classify(email_triage, ollama, as_category="general")
    ollama.stalls(email_triage.cases[0].email, seconds=1, times=100)

    result = drift()

    assert result.exit_code == 4
    assert "The Run stopped with 7 of 8 cases scored, so there is no gate decision." in result.stderr
    assert slack.messages == []


@pytest.mark.parametrize(
    ("failure", "reason"),
    [
        ({"status": 500}, "Slack answered HTTP 500"),
        ({"error": httpx2.ConnectError("Connection refused")}, "could not reach Slack (ConnectError)"),
    ],
    ids=["refused", "unreachable"],
)
def test_an_alert_slack_does_not_take_exits_4_after_reporting_the_run(
    email_triage, ollama, http, drift, monkeypatch, failure, reason
):
    monkeypatch.setenv("SLACK__WEBHOOK_URL", WEBHOOK)
    http.slack_webhook(WEBHOOK, **failure)
    email_triage.baseline()
    classify(email_triage, ollama, as_category="general")

    result = drift()

    assert result.exit_code == 4
    assert "Gate status: CRITICAL" in result.stdout
    assert f"The Provider drift alert was not delivered: {reason}." in result.stderr
    assert "secret-token" not in result.stdout + result.stderr


def test_under_format_json_an_alert_slack_does_not_take_is_reported_in_the_json(email_triage, ollama, http, drift, monkeypatch):
    monkeypatch.setenv("SLACK__WEBHOOK_URL", WEBHOOK)
    http.slack_webhook(WEBHOOK, status=500)
    email_triage.baseline()
    classify(email_triage, ollama, as_category="general")

    result = drift("--format", "json")

    report = json.loads(result.stdout)
    assert result.exit_code == 4
    assert report["status"] == "critical"
    assert report["alert"]["error"] == "Slack answered HTTP 500"


def test_an_unmigrated_run_history_is_an_infrastructure_error_before_any_llm_call(email_triage, run_cli):
    email_triage.baseline()

    result = run_cli("drift", "provider", "email-triage")

    assert result.exit_code == 4
    assert "regression-detector db upgrade" in result.stderr


def test_an_unexpected_error_is_an_infrastructure_error(email_triage, ollama, slack, drift):
    email_triage.baseline()
    classify(email_triage, ollama)
    ollama.crashes_classification(email_triage.cases[0].email)

    result = drift(crash_expected=True)

    assert result.exit_code == 4
    assert slack.messages == []
