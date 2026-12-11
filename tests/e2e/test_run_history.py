"""run, history, export-baseline, drift and db upgrade end to end: the Run history lives where DB__URL points."""

from pathlib import Path

import pytest


def _classify_every_case(suite, ollama, as_category=None):
    for case in suite.cases:
        ollama.classifies(case.email, as_category or case.expected_category)


def _run(run_cli, suite, *extra):
    return run_cli("run", "--prompt", str(suite.prompt), "--dataset", str(suite.dataset), "--no-report", *extra)


def test_run_stores_the_run_in_the_database_db_url_points_at(suite, ollama, run_cli, monkeypatch):
    monkeypatch.setenv("LLM__MODEL", "candidate-model")
    monkeypatch.setenv("DB__URL", "sqlite:///history/custom.db")
    run_cli("db", "upgrade")
    _classify_every_case(suite, ollama)

    run = _run(run_cli, suite)
    monkeypatch.delenv("DB__URL")
    history = run_cli("history", "--db", "history/custom.db")

    assert run.exit_code == 0
    assert "candidate-model" in history.stdout


def test_db_upgrade_prepares_an_empty_history(run_cli):
    upgrade = run_cli("db", "upgrade")
    history = run_cli("history")

    assert upgrade.exit_code == 0
    assert history.exit_code == 0
    assert history.stderr == ""


@pytest.mark.parametrize(
    ("command", "upgrade"),
    [
        (["history"], "regression-detector db upgrade"),
        (["drift"], "regression-detector db upgrade"),
        (["export-baseline", "--out", "baseline.json"], "regression-detector db upgrade"),
        (["history", "--db", "other history.db"], "regression-detector db upgrade --db 'other history.db'"),
    ],
)
def test_a_command_on_a_history_without_migrations_fails_naming_db_upgrade(run_cli, command, upgrade):
    result = run_cli(*command)

    assert result.exit_code == 1
    assert upgrade in result.stderr


def test_run_on_a_history_without_migrations_fails_before_calling_the_llm(suite, run_cli):
    # No case is scripted, so any call to the LLM fails the test
    result = _run(run_cli, suite)

    assert result.exit_code == 1
    assert "regression-detector db upgrade" in result.stderr


def test_an_unreachable_postgres_history_fails_without_revealing_its_password(run_cli, monkeypatch):
    # Nothing listens on port 1, so the connection is refused at once
    monkeypatch.setenv("DB__URL", "postgresql://detector:s3cret@127.0.0.1:1/history")

    result = run_cli("history")

    assert result.exit_code == 1
    assert "detector:***@127.0.0.1:1/history" in result.stderr
    assert "s3cret" not in result.stderr


def test_run_blocks_a_critical_drop_from_the_last_stored_run(suite, ollama, run_cli):
    run_cli("db", "upgrade")
    _classify_every_case(suite, ollama)
    first = _run(run_cli, suite)
    _classify_every_case(suite, ollama, as_category="general")

    second = _run(run_cli, suite)

    assert first.exit_code == 0
    assert second.exit_code == 2


def test_compare_baseline_accepts_the_baseline_file_export_baseline_writes(suite, ollama, run_cli, compare):
    run_cli("db", "upgrade")
    _classify_every_case(suite, ollama)
    _run(run_cli, suite)

    exported = run_cli("export-baseline", "--out", "baselines/exported.json")
    result = compare(Path("baselines/exported.json"))

    assert exported.exit_code == 0
    assert result.exit_code == 0


def test_export_baseline_without_stored_runs_fails(run_cli):
    run_cli("db", "upgrade")

    result = run_cli("export-baseline", "--out", "baselines/exported.json")

    assert result.exit_code == 1
    assert result.stderr == ""
    assert not Path("baselines/exported.json").exists()


def test_drift_fails_when_the_moving_average_falls_below_its_threshold(suite, ollama, run_cli, monkeypatch):
    monkeypatch.setenv("DRIFT_WINDOW", "2")
    run_cli("db", "upgrade")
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
