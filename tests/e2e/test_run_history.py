"""history, drift and db upgrade end to end: the Run history gate records each Run in, where DB__URL points."""

import json

import pytest

from regression_detector.domain.models import Price
from regression_detector.repositories.run_history import RunHistory

from .conftest import VARIANT_MODEL, classify


def test_gate_stores_the_run_in_the_database_db_url_points_at(email_triage, ollama, run_cli, monkeypatch):
    monkeypatch.setenv("DB__URL", "sqlite:///history/custom.db")
    run_cli("db", "upgrade")
    classify(email_triage, ollama)

    gated = run_cli("gate", "email-triage")
    monkeypatch.delenv("DB__URL")
    history = run_cli("history", "--db", "history/custom.db")

    # Without a Baseline the gate requires Promotion, and stores the Run all the same
    assert gated.exit_code == 3
    assert VARIANT_MODEL in history.stdout


def test_gate_stores_the_run_with_the_price_its_variant_declares(email_triage, ollama, gate):
    email_triage.priced((0.8, 4))
    classify(email_triage, ollama)

    gate()

    # The CLI lists no Price, so the Run is read back through Run history itself, at the default URL
    with RunHistory("sqlite:///results/eval.db") as history:
        stored = history.latest_run()
    assert stored.price == Price(input_usd_per_mtok=0.8, output_usd_per_mtok=4)
    calls = {(vote.latency_ms, vote.input_tokens, vote.output_tokens) for case in stored.result_cases for vote in case.votes}
    assert calls == {(250.0, 120, 30)}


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
        (["history", "--db", "other history.db"], "regression-detector db upgrade --db 'other history.db'"),
    ],
)
def test_a_command_on_a_history_without_migrations_fails_naming_db_upgrade(run_cli, command, upgrade):
    result = run_cli(*command)

    assert result.exit_code == 1
    assert upgrade in result.stderr


def test_an_unreachable_postgres_history_fails_without_revealing_its_password(run_cli, monkeypatch):
    # Nothing listens on port 1, so the connection is refused at once
    monkeypatch.setenv("DB__URL", "postgresql://detector:s3cret@127.0.0.1:1/history")

    result = run_cli("history")

    assert result.exit_code == 1
    assert "detector:***@127.0.0.1:1/history" in result.stderr
    assert "s3cret" not in result.stderr


def _gate_right_then_wrong(email_triage, ollama, gate):
    """Store two Runs: every case right (100%), then every case answered general (25%)."""
    classify(email_triage, ollama)
    gate()
    classify(email_triage, ollama, as_category="general")
    gate()


def test_drift_fails_when_the_moving_average_falls_below_its_threshold(email_triage, ollama, gate, run_cli, monkeypatch):
    monkeypatch.setenv("DRIFT_WINDOW", "2")
    _gate_right_then_wrong(email_triage, ollama, gate)

    monkeypatch.setenv("DRIFT_THRESHOLD", "0.9")
    drifting = run_cli("drift")
    monkeypatch.setenv("DRIFT_THRESHOLD", "0.5")
    steady = run_cli("drift")

    assert drifting.exit_code == 1
    assert steady.exit_code == 0


def test_history_lists_each_stored_run_in_a_table(email_triage, ollama, gate, run_cli):
    classify(email_triage, ollama)
    gate()

    result = run_cli("history")

    assert result.exit_code == 0
    assert "Accuracy" in result.stdout
    assert VARIANT_MODEL in result.stdout
    assert "100.00%" in result.stdout


def test_history_says_so_when_no_run_is_stored(run_cli):
    run_cli("db", "upgrade")

    result = run_cli("history")

    assert result.exit_code == 0
    assert "No stored Runs." in result.stdout


def test_history_lists_the_stored_runs_as_json(email_triage, ollama, gate, run_cli):
    _gate_right_then_wrong(email_triage, ollama, gate)

    result = run_cli("history", "--format", "json")

    runs = json.loads(result.stdout)["runs"]
    assert [(run["model"], run["prompt_version"], run["accuracy"]) for run in runs] == [
        (VARIANT_MODEL, 1, 1.0),
        (VARIANT_MODEL, 1, 0.25),
    ]


def test_db_upgrade_names_the_revision_it_reached(run_cli):
    text = run_cli("db", "upgrade")
    as_json = run_cli("db", "upgrade", "--format", "json")

    assert "Run history is at the latest migration, 0005." in text.stdout
    assert json.loads(as_json.stdout) == {"revision": "0005"}


def test_drift_reports_the_moving_average_against_its_threshold(email_triage, ollama, gate, run_cli, monkeypatch):
    monkeypatch.setenv("DRIFT_WINDOW", "2")
    monkeypatch.setenv("DRIFT_THRESHOLD", "0.9")
    classify(email_triage, ollama)
    gate()

    too_few = run_cli("drift")
    classify(email_triage, ollama, as_category="general")
    gate()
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
