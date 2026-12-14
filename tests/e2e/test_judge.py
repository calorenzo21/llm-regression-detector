"""The Judge end to end: its own model and timeout, on the same fake Ollama."""

import json


def _classify_all_correctly(suite, ollama):
    for case in suite.cases:
        ollama.classifies(case.email, case.expected_category, summary=f"Summary of {case.id}.")


def test_the_judge_grades_on_its_own_model(suite, ollama, compare, monkeypatch):
    monkeypatch.setenv("LLM__MODEL", "candidate-model")
    monkeypatch.setenv("JUDGE__MODEL", "judge-model")
    _classify_all_correctly(suite, ollama)
    for case in suite.cases:
        ollama.judges(f"Summary of {case.id}.", score=4)

    result = compare(suite.baseline(suite.all_correct()), "--judge")

    assert result.exit_code == 0
    assert "Mean summary score (Judge, 1 to 5): 4.00" in result.stdout
    models_by_schema = {(tuple(sorted(chat["format"]["properties"])), chat["model"]) for chat in ollama.chats}
    assert models_by_schema == {(("category", "summary"), "candidate-model"), (("reasoning", "score"), "judge-model")}


def test_an_unparseable_verdict_leaves_its_case_unscored(suite, ollama, compare):
    _classify_all_correctly(suite, ollama)
    *graded, garbled = suite.cases
    for case in graded:
        ollama.judges(f"Summary of {case.id}.", score=4)
    ollama.answers_verdict(f"Summary of {garbled.id}.", "I would give it a four.")

    result = compare(suite.baseline(suite.all_correct()), "--judge")

    assert result.exit_code == 0
    assert "Mean summary score (Judge, 1 to 5): 4.00" in result.stdout


def test_the_gate_shows_how_the_judges_mean_score_moved_from_a_scored_baseline(suite, ollama, compare):
    _classify_all_correctly(suite, ollama)
    for case in suite.cases:
        ollama.judges(f"Summary of {case.id}.", score=3)

    result = compare(suite.baseline(suite.all_correct(), summary_score=4), "--judge")

    assert "Mean summary score (Judge): -1.00 of 5" in result.stdout


def test_the_judges_mean_score_and_model_are_in_the_json(suite, ollama, compare, monkeypatch):
    monkeypatch.setenv("JUDGE__MODEL", "judge-model")
    _classify_all_correctly(suite, ollama)
    *graded, low = suite.cases
    for case in graded:
        ollama.judges(f"Summary of {case.id}.", score=4)
    ollama.judges(f"Summary of {low.id}.", score=2)

    result = compare(suite.baseline(suite.all_correct()), "--judge", "--format", "json")

    gate = json.loads(result.stdout)
    assert gate["metrics"]["avg_summary_score"] == 3.5
    assert gate["candidate"]["judge_model"] == "judge-model"


def test_a_verdict_slower_than_the_judge_timeout_stops_the_run(suite, ollama, compare, monkeypatch):
    monkeypatch.setenv("LLM__TIMEOUT_SECONDS", "5")
    monkeypatch.setenv("JUDGE__TIMEOUT_SECONDS", "0.05")
    _classify_all_correctly(suite, ollama)
    for case in suite.cases:
        ollama.judges(f"Summary of {case.id}.", score=4, after_seconds=1)

    result = compare(suite.baseline(suite.all_correct()), "--judge")

    assert result.exit_code == 1
    assert "did not answer within 0.05s" in result.stderr
