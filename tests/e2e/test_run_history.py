"""run, history, export-baseline, drift and db upgrade end to end: the Run history lives where DB__URL points."""

import json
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


def test_history_lists_each_stored_run_in_a_table(suite, ollama, run_cli, monkeypatch):
    monkeypatch.setenv("LLM__MODEL", "candidate-model")
    run_cli("db", "upgrade")
    _classify_every_case(suite, ollama)
    _run(run_cli, suite)

    result = run_cli("history")

    assert result.exit_code == 0
    assert "Accuracy" in result.stdout
    assert "candidate-model" in result.stdout
    assert "100.00%" in result.stdout


def test_history_says_so_when_no_run_is_stored(run_cli):
    run_cli("db", "upgrade")

    result = run_cli("history")

    assert result.exit_code == 0
    assert "No stored Runs." in result.stdout


def test_history_lists_the_stored_runs_as_json(suite, ollama, run_cli, monkeypatch):
    monkeypatch.setenv("LLM__MODEL", "candidate-model")
    run_cli("db", "upgrade")
    _classify_every_case(suite, ollama)
    _run(run_cli, suite)
    _classify_every_case(suite, ollama, as_category="general")
    _run(run_cli, suite)

    result = run_cli("history", "--format", "json")

    runs = json.loads(result.stdout)["runs"]
    assert [(run["model"], run["prompt_version"], run["accuracy"]) for run in runs] == [
        ("candidate-model", 1, 1.0),
        ("candidate-model", 1, 0.25),
    ]


def test_db_upgrade_names_the_revision_it_reached(run_cli):
    text = run_cli("db", "upgrade")
    as_json = run_cli("db", "upgrade", "--format", "json")

    assert "Run history is at the latest migration, 0003." in text.stdout
    assert json.loads(as_json.stdout) == {"revision": "0003"}


def test_export_baseline_names_the_file_and_the_run_it_wrote(suite, ollama, run_cli):
    run_cli("db", "upgrade")
    _classify_every_case(suite, ollama)
    _run(run_cli, suite)
    [stored] = json.loads(run_cli("history", "--format", "json").stdout)["runs"]

    text = run_cli("export-baseline", "--out", "baselines/text.json")
    as_json = run_cli("export-baseline", "--out", "baselines/exported.json", "--format", "json")

    assert f"Wrote the latest stored Run ({stored['id'][:8]}, accuracy 100.00%) to baselines/text.json" in text.stdout
    assert json.loads(as_json.stdout) == {
        "baseline": {"path": "baselines/exported.json", "run_id": stored["id"], "accuracy": 1.0}
    }


def test_export_baseline_without_stored_runs_writes_null_as_json(run_cli):
    run_cli("db", "upgrade")

    result = run_cli("export-baseline", "--out", "baselines/exported.json", "--format", "json")

    assert result.exit_code == 1
    assert json.loads(result.stdout) == {"baseline": None}


def test_drift_reports_the_moving_average_against_its_threshold(suite, ollama, run_cli, monkeypatch):
    monkeypatch.setenv("DRIFT_WINDOW", "2")
    monkeypatch.setenv("DRIFT_THRESHOLD", "0.9")
    run_cli("db", "upgrade")
    _classify_every_case(suite, ollama)
    _run(run_cli, suite)

    too_few = run_cli("drift")
    _classify_every_case(suite, ollama, as_category="general")
    _run(run_cli, suite)
    text = run_cli("drift")
    as_json = run_cli("drift", "--format", "json")

    assert "Drift needs 2 stored Runs; Run history has 1." in too_few.stdout
    assert "Drift detected: the moving average of the last 2 Runs is 62.50%, below the 90% threshold." in text.stdout
    assert as_json.exit_code == 1
    assert json.loads(as_json.stdout) == {
        "window": 2,
        "threshold": 0.9,
        "runs_available": 2,
        "moving_average": 0.625,
        "detected": True,
    }


def test_the_first_run_has_nothing_to_compare_with_and_is_stored(suite, ollama, run_cli):
    run_cli("db", "upgrade")
    _classify_every_case(suite, ollama)

    result = _run(run_cli, suite)

    assert result.exit_code == 0
    assert "No stored Run to compare with yet." in result.stdout
    assert "Run saved to Run history." in result.stdout


def test_the_first_run_has_no_gate_status_in_the_json(suite, ollama, run_cli):
    run_cli("db", "upgrade")
    _classify_every_case(suite, ollama)

    result = _run(run_cli, suite, "--format", "json")

    gate = json.loads(result.stdout)
    assert result.exit_code == 0
    assert (gate["status"], gate["baseline"], gate["comparison"], gate["saved"]) == (None, None, None, True)


def test_run_reports_a_critical_drop_and_the_drift_it_causes_as_json(suite, ollama, run_cli, monkeypatch):
    monkeypatch.setenv("DRIFT_WINDOW", "2")
    run_cli("db", "upgrade")
    _classify_every_case(suite, ollama)
    _run(run_cli, suite)
    _classify_every_case(suite, ollama, as_category="general")

    result = _run(run_cli, suite, "--format", "json")

    gate = json.loads(result.stdout)
    assert result.exit_code == 2
    assert gate["status"] == "critical"
    assert gate["drift"] == {"window": 2, "threshold": 0.85, "runs_available": 2, "moving_average": 0.625, "detected": True}
    assert gate["saved"] is True


def test_run_says_so_when_the_golden_dataset_changed_since_the_last_stored_run(suite, ollama, run_cli):
    run_cli("db", "upgrade")
    _classify_every_case(suite, ollama)
    _run(run_cli, suite)
    suite.dataset.write_text("".join(case.model_dump_json() + "\n" for case in suite.cases[:3]))

    text = _run(run_cli, suite, "--no-save")
    as_json = _run(run_cli, suite, "--no-save", "--format", "json")

    assert text.exit_code == 0
    assert "The Golden dataset changed since the Baseline" in text.stdout
    gate = json.loads(as_json.stdout)
    assert gate["baseline"] is not None
    assert (gate["status"], gate["comparison"]) == (None, None)


def test_run_warns_when_a_stored_prompt_version_was_edited_without_a_new_version(suite, ollama, run_cli):
    run_cli("db", "upgrade")
    _classify_every_case(suite, ollama)
    _run(run_cli, suite)
    prompt = json.loads(suite.prompt.read_text())
    suite.prompt.write_text(json.dumps({**prompt, "system_prompt": "Classify the support email in one word."}))

    result = _run(run_cli, suite)

    assert result.exit_code == 0
    assert "Prompt v1 differs from the stored Runs of that version" in result.stdout
    assert "Was it edited without a new version?" in result.stdout
