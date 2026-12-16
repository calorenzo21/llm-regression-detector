"""gate repeats every case as its Suite declares, with at most LLM__CONCURRENCY calls in flight, and keeps the cases in order."""

import json

import pytest

from .conftest import SUITE_YAML, classify


def test_each_case_is_classified_as_many_times_as_suite_yaml_repeats_it(email_triage, ollama, gate):
    (email_triage.directory / "suite.yaml").write_text(SUITE_YAML + "repeats: 2\n")
    classify(email_triage, ollama)

    document = json.loads(gate("--format", "json").stdout)

    assert len(ollama.chats) == 8 * 2
    assert {len(case["votes"]) for case in document["candidate"]["cases"]} == {2}


def test_each_case_repeats_three_times_by_default(email_triage, ollama, gate):
    classify(email_triage, ollama)

    result = gate()

    assert len(ollama.chats) == 8 * 3
    assert "Gating Suite email-triage" in result.stdout
    assert "8 cases, 3 repeats each" in result.stdout


def test_a_suite_that_runs_each_case_once_says_so(email_triage, ollama, gate):
    (email_triage.directory / "suite.yaml").write_text(SUITE_YAML + "repeats: 1\n")
    classify(email_triage, ollama)

    result = gate()

    assert len(ollama.chats) == 8
    assert "8 cases, 1 repeat each" in result.stdout


@pytest.mark.parametrize(("setting", "bound"), [("3", 3), (None, 8)], ids=["set to 3", "default"])
def test_llm_concurrency_bounds_the_calls_in_flight(email_triage, ollama, gate, monkeypatch, setting, bound):
    # 12 cases, more than the default bound
    email_triage.add_cases(4)
    if setting is not None:
        monkeypatch.setenv("LLM__CONCURRENCY", setting)
    for case in email_triage.cases:
        ollama.classifies(case.email, case.expected_category, after_seconds=0.01)

    gate()

    assert ollama.most_in_flight == bound


def test_the_cases_keep_the_golden_datasets_order_whatever_order_they_finish_in(email_triage, ollama, gate, tmp_path):
    # The earlier a case is in the Golden dataset, the slower its answers, so the last case finishes first
    for position, case in enumerate(email_triage.cases):
        ollama.classifies(case.email, case.expected_category, after_seconds=0.003 * (len(email_triage.cases) - position))

    result = gate("--verbose")

    report = json.loads((tmp_path / "reports" / "email-triage.json").read_text())
    assert "Case 1/8 general-002: pass" in result.stderr
    assert [case["case_id"] for case in report["candidate"]["cases"]] == [case.id for case in email_triage.cases]
