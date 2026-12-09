"""The Judge end to end: its own model and timeout, on the same fake Ollama."""


def _compare_with_judge(run_cli, suite):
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
        "--judge",
    )


def _classify_all_correctly(suite, ollama):
    for case in suite.cases:
        ollama.classifies(case.email, case.expected_category, summary=f"Summary of {case.id}.")


def test_the_judge_grades_on_its_own_model(suite, ollama, run_cli, monkeypatch):
    monkeypatch.setenv("LLM__MODEL", "candidate-model")
    monkeypatch.setenv("JUDGE__MODEL", "judge-model")
    _classify_all_correctly(suite, ollama)
    for case in suite.cases:
        ollama.judges(f"Summary of {case.id}.", score=4)

    result = _compare_with_judge(run_cli, suite)

    assert result.exit_code == 0
    assert "Calidad media del resumen (judge 1-5): 4.00" in result.stdout
    models_by_schema = {(tuple(sorted(chat["format"]["properties"])), chat["model"]) for chat in ollama.chats}
    assert models_by_schema == {(("category", "summary"), "candidate-model"), (("reasoning", "score"), "judge-model")}


def test_an_unparseable_verdict_leaves_its_case_unscored(suite, ollama, run_cli):
    _classify_all_correctly(suite, ollama)
    *graded, garbled = suite.cases
    for case in graded:
        ollama.judges(f"Summary of {case.id}.", score=4)
    ollama.answers_verdict(f"Summary of {garbled.id}.", "I would give it a four.")

    result = _compare_with_judge(run_cli, suite)

    assert result.exit_code == 0
    assert "Calidad media del resumen (judge 1-5): 4.00" in result.stdout


def test_each_call_is_bounded_by_its_configured_timeout(suite, ollama, http, run_cli, monkeypatch):
    monkeypatch.setenv("LLM__TIMEOUT_SECONDS", "7")
    monkeypatch.setenv("JUDGE__TIMEOUT_SECONDS", "30")
    monkeypatch.setenv("JUDGE__MODEL", "judge-model")
    _classify_all_correctly(suite, ollama)
    for case in suite.cases:
        ollama.judges(f"Summary of {case.id}.", score=4)

    _compare_with_judge(run_cli, suite)

    read_timeouts = {
        ("judge" if b'"judge-model"' in request.content else "classifier", request.extensions["timeout"]["read"])
        for request in http.requests
    }
    assert read_timeouts == {("classifier", 7.0), ("judge", 30.0)}
