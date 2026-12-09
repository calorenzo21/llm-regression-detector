"""run and history end to end: the Run history lives where DB__URL points."""


def test_run_stores_the_run_in_the_database_db_url_points_at(suite, ollama, run_cli, monkeypatch):
    monkeypatch.setenv("LLM__MODEL", "candidate-model")
    monkeypatch.setenv("DB__URL", "sqlite:///history/custom.db")
    for case in suite.cases:
        ollama.classifies(case.email, case.expected_category)

    run = run_cli("run", "--prompt", str(suite.prompt), "--dataset", str(suite.dataset), "--no-report")
    monkeypatch.delenv("DB__URL")
    history = run_cli("history", "--db", "history/custom.db")

    assert run.exit_code == 0
    assert "candidate-model" in history.stdout
