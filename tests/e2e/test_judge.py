"""gate with a Judge the Suite declares: it grades one summary per case on every Run, and a drop in its mean warns or
blocks. The Variant classifies on Ollama and the Judge grades on Anthropic, each through the fake HTTP transport."""

import json
from pathlib import Path

import pytest

from regression_detector.domain.models import Category

from .conftest import JUDGE_MODEL, JUDGE_RUBRIC


def _summary(case_id: str) -> str:
    return f"Summary of {case_id}."


def _classify_and_judge(suite, classifier, judge, scores):
    """Classify every case right, each with a summary of its own, and have the Judge give each summary its score:
    `scores` is every case's, or each case's by id."""
    for case in suite.cases:
        classifier.classifies(case.email, case.expected_category, summary=_summary(case.id))
        judge.judges(_summary(case.id), scores if isinstance(scores, int) else scores[case.id])


def _by_case(suite, scores):
    """`scores` in the order of the Suite's cases, by case id."""
    return {case.id: score for case, score in zip(suite.cases, scores, strict=True)}


def test_the_judge_the_suite_declares_grades_each_cases_summary_with_its_rubric(email_triage, ollama, anthropic, gate):
    email_triage.judged_by()
    email_triage.baseline(judge_scores=4)
    scores = [5, 4, 4, 3, 5, 4, 2, 5]
    _classify_and_judge(email_triage, ollama, anthropic, _by_case(email_triage, scores))

    result = gate("--format", "json")
    document = json.loads(result.stdout)

    assert result.exit_code == 0
    assert [case["judge_score"] for case in document["candidate"]["cases"]] == scores
    assert document["candidate"]["judge_mean"] == 4.0
    case = email_triage.cases[0]
    [request] = [request for request in anthropic.verdict_requests if case.email in request["messages"][-1]["content"]]
    assert (request["model"], request["system"]) == (JUDGE_MODEL, JUDGE_RUBRIC)
    assert case.expected_summary in request["messages"][-1]["content"]
    assert _summary(case.id) in request["messages"][-1]["content"]


def test_the_judge_grades_one_summary_per_case_the_first_that_voted_for_its_majority(email_triage, ollama, anthropic, gate):
    # The Suite repeats each case 3 times
    email_triage.judged_by()
    email_triage.baseline(judge_scores=4)
    for case in email_triage.cases:
        other = next(category for category in Category if category != case.expected_category)
        summaries = [f"Outvoted summary of {case.id}.", f"First majority summary of {case.id}.", f"Last summary of {case.id}."]
        ollama.classifies_in_turn(case.email, [other, case.expected_category, case.expected_category], summaries)
        for summary, score in zip(summaries, (1, 5, 2), strict=True):
            anthropic.judges(summary, score)

    document = json.loads(gate("--format", "json").stdout)

    assert len(anthropic.verdict_requests) == len(email_triage.cases)
    assert {case["judge_score"] for case in document["candidate"]["cases"]} == {5}


def test_a_case_without_a_majority_has_no_summary_to_grade_and_is_left_unscored(email_triage, ollama, anthropic, gate):
    email_triage.judged_by()
    email_triage.baseline(judge_scores=4)
    _classify_and_judge(email_triage, ollama, anthropic, 4)
    split = email_triage.cases[0]
    ollama.classifies_in_turn(split.email, [Category.BILLING, Category.TECHNICAL, Category.ACCOUNT])

    result = gate("--format", "json")
    document = json.loads(result.stdout)

    assert len(anthropic.verdict_requests) == len(email_triage.cases) - 1
    assert document["candidate"]["cases"][0]["judge_score"] is None
    assert document["candidate"]["judge_mean"] == 4.0
    assert f"The Judge left case {split.id} unscored: no category won a majority of its votes" in result.stderr


def test_a_verdict_that_does_not_parse_leaves_its_case_unscored_and_the_mean_is_over_the_rest(
    email_triage, ollama, anthropic, gate
):
    email_triage.judged_by()
    email_triage.baseline(judge_scores=4)
    _classify_and_judge(email_triage, ollama, anthropic, {case.id: 4 for case in email_triage.cases} | {"billing-002": 2})
    unscored = email_triage.cases[0]
    anthropic.answers_verdict(_summary(unscored.id), "Five out of five.")

    result = gate("--format", "json")
    document = json.loads(result.stdout)

    assert result.exit_code == 0
    assert document["candidate"]["cases"][0]["judge_score"] is None
    # Six 4s and a 2 over the seven scored cases
    assert document["candidate"]["judge_mean"] == 26 / 7
    assert f"WARNING: The Judge left case {unscored.id} unscored: {JUDGE_MODEL} answered outside the JudgeVerdict schema" in (
        result.stderr
    )


@pytest.mark.parametrize(
    ("lower", "exit_code", "status", "signal"),
    [
        # Three of eight 4s drop to 3: the mean drops 0.375
        (3, 0, "WARNING", "Judge mean dropped 0.38 (warning at 0.3 or more)"),
        # Five of eight: it drops 0.625, with every case still passing
        (5, 1, "CRITICAL", "Judge mean dropped 0.62 (critical at 0.6 or more)"),
    ],
    ids=["warns", "blocks"],
)
def test_a_drop_in_the_judge_mean_warns_or_blocks_and_the_output_shows_it(
    email_triage, ollama, anthropic, gate, lower, exit_code, status, signal
):
    email_triage.judged_by()
    email_triage.baseline(judge_scores=4)
    _classify_and_judge(email_triage, ollama, anthropic, _by_case(email_triage, [3] * lower + [4] * (8 - lower)))

    result = gate()

    assert result.exit_code == exit_code
    mean = (3 * lower + 4 * (8 - lower)) / 8
    assert f"Judge mean: 4.00 → {mean:.2f} ({mean - 4:+.2f})" in result.stdout
    assert signal in result.stdout
    assert f"Gate status: {status}" in result.stdout


def test_the_gate_names_the_judge_it_grades_with(email_triage, ollama, anthropic, gate):
    email_triage.judged_by()
    email_triage.baseline(judge_scores=4)
    _classify_and_judge(email_triage, ollama, anthropic, 4)

    result = gate()

    assert f"Judge anthropic {JUDGE_MODEL}" in result.stdout.splitlines()[0]


def test_a_judge_that_keeps_failing_stops_the_run_with_no_gate_decision(email_triage, ollama, anthropic, gate, monkeypatch):
    # One of the Variant's calls and one of the Judge's in flight at a time, each taken in the order the cases ask for it,
    # so the last case is the last the Judge grades and every other case is scored before its verdict fails, however long
    # the calls take
    monkeypatch.setenv("LLM__CONCURRENCY", "1")
    monkeypatch.setenv("JUDGE__CONCURRENCY", "1")
    email_triage.judged_by()
    email_triage.baseline(judge_scores=4)
    _classify_and_judge(email_triage, ollama, anthropic, 4)
    anthropic.fails_verdict(_summary(email_triage.cases[-1].id), 529)

    result = gate()

    assert result.exit_code == 4
    assert "Anthropic answered HTTP 529" in result.stderr
    assert "(gave up after 3 retries)" in result.stderr
    assert "The Run stopped with 7 of 8 cases scored, so there is no gate decision." in result.stderr
    assert "Gate status" not in result.stdout
    report = json.loads(Path("reports/email-triage.json").read_text())
    assert (report["status"], report["candidate"]["complete"]) == (None, False)


def test_a_judge_on_anthropic_without_an_api_key_stops_the_gate_before_any_call(email_triage, ollama, gate):
    email_triage.judged_by()
    email_triage.baseline(judge_scores=4)

    result = gate()

    assert result.exit_code == 2
    assert "The Judge runs on anthropic, which needs an API key: set LLM__ANTHROPIC_API_KEY." in result.stderr
    assert ollama.chats == []


@pytest.mark.parametrize("setting", ["1", "3"])
def test_the_judge_has_at_most_judge_concurrency_calls_in_flight(email_triage, ollama, anthropic, gate, monkeypatch, setting):
    monkeypatch.setenv("JUDGE__CONCURRENCY", setting)
    email_triage.judged_by()
    email_triage.baseline(judge_scores=4)
    for case in email_triage.cases:
        ollama.classifies(case.email, case.expected_category, summary=_summary(case.id))
        anthropic.judges(_summary(case.id), 4, after_seconds=0.01)

    assert gate().exit_code == 0

    assert anthropic.most_in_flight == int(setting)


def test_a_judge_call_past_judge_timeout_is_retried(email_triage, ollama, anthropic, gate, monkeypatch, clock):
    monkeypatch.setenv("JUDGE__TIMEOUT_SECONDS", "0.05")
    email_triage.judged_by()
    email_triage.baseline(judge_scores=4)
    _classify_and_judge(email_triage, ollama, anthropic, 4)
    anthropic.stalls_verdict(_summary(email_triage.cases[0].id), seconds=1)

    result = gate()

    assert result.exit_code == 0
    assert len(clock.waits) == 1
    assert len(anthropic.verdict_requests) == len(email_triage.cases) + 1


def test_a_judge_on_ollama_grades_on_the_model_the_suite_declares(email_triage, ollama, gate):
    email_triage.judged_by(provider="ollama", model="judge-model")
    email_triage.baseline(judge_scores=4)
    _classify_and_judge(email_triage, ollama, ollama, 5)

    document = json.loads(gate("--format", "json").stdout)

    assert document["candidate"]["judge_mean"] == 5.0
    judge_chats = [chat for chat in ollama.chats if "score" in chat["format"]["properties"]]
    assert {chat["model"] for chat in judge_chats} == {"judge-model"}
    assert len(judge_chats) == len(email_triage.cases)


def test_promotion_keeps_the_judge_scores_and_mean_in_the_baseline_file(email_triage, ollama, anthropic, gate, run_cli):
    email_triage.judged_by()
    _classify_and_judge(email_triage, ollama, anthropic, _by_case(email_triage, [5, 4, 4, 3, 5, 4, 2, 5]))
    assert gate().exit_code == 3

    promoted = run_cli("promote", "email-triage", "--run", "reports/email-triage.json")

    assert promoted.exit_code == 0
    assert "Judge mean 4.00" in promoted.stdout
    baseline = json.loads(email_triage.baseline_file.read_text())
    assert baseline["judge_mean"] == 4.0
    assert [case["judge_score"] for case in baseline["cases"]] == [5, 4, 4, 3, 5, 4, 2, 5]


def test_run_history_keeps_each_runs_judge_mean(email_triage, ollama, anthropic, gate, run_cli):
    email_triage.judged_by()
    email_triage.baseline(judge_scores=4)
    _classify_and_judge(email_triage, ollama, anthropic, _by_case(email_triage, [5, 4, 4, 3, 5, 4, 2, 5]))
    gate()

    [run] = json.loads(run_cli("history", "--format", "json").stdout)["runs"]

    assert run["judge_mean"] == 4.0


def test_the_json_report_compares_the_judge_mean_with_the_baselines(email_triage, ollama, anthropic, gate):
    email_triage.judged_by()
    email_triage.baseline(judge_scores=4)
    _classify_and_judge(email_triage, ollama, anthropic, _by_case(email_triage, [3, 3, 4, 4, 4, 4, 4, 4]))

    comparison = json.loads(gate("--format", "json").stdout)["comparison"]

    assert (comparison["baseline_judge_mean"], comparison["candidate_judge_mean"]) == (4.0, 3.75)
    assert comparison["judge_mean_delta"] == -0.25


def test_the_html_report_scores_the_judge_mean_against_the_baselines(email_triage, ollama, anthropic, gate):
    email_triage.judged_by()
    email_triage.baseline(judge_scores=4)
    _classify_and_judge(email_triage, ollama, anthropic, _by_case(email_triage, [3, 3, 4, 4, 4, 4, 4, 4]))

    gate()

    html = Path("reports/email-triage.html").read_text()
    assert "<tr><td><b>Judge mean</b></td><td>8</td><td>4.00</td><td>3.75</td>" in html
    assert "-0.25</td></tr>" in html


def test_a_baseline_the_judge_scored_no_case_of_shows_its_mean_unavailable_and_raises_no_signal(
    email_triage, ollama, anthropic, gate
):
    email_triage.judged_by()
    email_triage.baseline()
    _classify_and_judge(email_triage, ollama, anthropic, 1)

    result = gate()

    assert result.exit_code == 0
    assert "Judge mean: unavailable → 1.00" in result.stdout
    assert "Gate status: OK" in result.stdout
