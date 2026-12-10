"""run, history, export-baseline and drift end to end: the Run history lives where DB__URL points."""

from pathlib import Path


def _classify_every_case(suite, ollama, as_category=None):
    for case in suite.cases:
        ollama.classifies(case.email, as_category or case.expected_category)


def _run(run_cli, suite, *extra):
    return run_cli("run", "--prompt", str(suite.prompt), "--dataset", str(suite.dataset), "--no-report", *extra)


def test_run_stores_the_run_in_the_database_db_url_points_at(suite, ollama, run_cli, monkeypatch):
    monkeypatch.setenv("LLM__MODEL", "candidate-model")
    monkeypatch.setenv("DB__URL", "sqlite:///history/custom.db")
    _classify_every_case(suite, ollama)

    run = _run(run_cli, suite)
    monkeypatch.delenv("DB__URL")
    history = run_cli("history", "--db", "history/custom.db")

    assert run.exit_code == 0
    assert "candidate-model" in history.stdout


def test_run_blocks_a_critical_drop_from_the_last_stored_run(suite, ollama, run_cli):
    _classify_every_case(suite, ollama)
    first = _run(run_cli, suite)
    _classify_every_case(suite, ollama, as_category="general")

    second = _run(run_cli, suite)

    assert first.exit_code == 0
    assert second.exit_code == 2


def test_compare_baseline_accepts_the_baseline_file_export_baseline_writes(suite, ollama, run_cli, compare):
    _classify_every_case(suite, ollama)
    _run(run_cli, suite)

    exported = run_cli("export-baseline", "--out", "baselines/exported.json")
    result = compare(Path("baselines/exported.json"))

    assert exported.exit_code == 0
    assert result.exit_code == 0


def test_export_baseline_without_stored_runs_fails(run_cli):
    result = run_cli("export-baseline", "--out", "baselines/exported.json")

    assert result.exit_code == 1
    assert not Path("baselines/exported.json").exists()


def test_drift_fails_when_the_moving_average_falls_below_its_threshold(suite, ollama, run_cli, monkeypatch):
    monkeypatch.setenv("DRIFT_WINDOW", "2")
    _classify_every_case(suite, ollama)
    _run(run_cli, suite)
    _classify_every_case(suite, ollama, as_category="general")
    _run(run_cli, suite)

    monkeypatch.setenv("DRIFT_THRESHOLD", "0.9")
    drifting = run_cli("drift")
    monkeypatch.setenv("DRIFT_THRESHOLD", "0.5")
    steady = run_cli("drift")

    assert drifting.exit_code == 1
    assert steady.exit_code == 0
