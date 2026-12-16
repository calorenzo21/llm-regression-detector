"""The migrations, on SQLite and on Postgres: the schema they create and the databases they adopt."""

import sqlite3
import uuid
from collections.abc import Iterator
from contextlib import closing, contextmanager
from datetime import UTC, datetime

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from sqlalchemy import Connection, inspect, text

from regression_detector.db import migrations
from regression_detector.db.engine import make_engine
from regression_detector.db.tables import Base
from regression_detector.domain.models import CaseResult, Category, Difficulty, Run, Vote
from regression_detector.exceptions import RunHistoryError, RunHistoryNotMigratedError
from regression_detector.repositories.run_history import RunHistory

# The schema the CLI created on every connect before migrations existed
LEGACY_SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    id              TEXT PRIMARY KEY,
    timestamp       TEXT NOT NULL,
    model           TEXT NOT NULL,
    prompt_version  INTEGER NOT NULL,
    prompt_hash     TEXT NOT NULL,
    dataset_version TEXT NOT NULL,
    judge_model     TEXT
);

CREATE TABLE IF NOT EXISTS case_results (
    run_id             TEXT    NOT NULL,
    case_id            TEXT    NOT NULL,
    expected_category  TEXT    NOT NULL,
    predicted_category TEXT    NOT NULL,
    expected_summary   TEXT    NOT NULL,
    predicted_summary  TEXT    NOT NULL,
    success            INTEGER NOT NULL,
    difficulty         TEXT    NOT NULL,
    latency_ms         REAL,
    input_tokens       INTEGER,
    output_tokens      INTEGER,
    summary_score      INTEGER,

    PRIMARY KEY (run_id, case_id),
    FOREIGN KEY (run_id) REFERENCES runs(id) ON DELETE CASCADE
);
"""


def _migrated(url: str) -> None:
    with RunHistory(url) as history:
        history.upgrade()


def _migrated_to(url: str, revision: str) -> None:
    """Apply the migrations up to `revision` only, as a version of the detector that stopped there did."""
    with _connection(url) as connection:
        config = Config()
        config.set_main_option("script_location", str(migrations.MIGRATIONS).replace("%", "%%"))
        config.attributes["connection"] = connection
        command.upgrade(config, revision)


@contextmanager
def _connection(url: str) -> Iterator[Connection]:
    """A connection to the database at `url`, past the repository, committed on exit."""
    engine = make_engine(url)
    try:
        with engine.begin() as connection:
            yield connection
    finally:
        engine.dispose()


def test_deleting_a_run_deletes_its_case_results_and_their_votes(database_url, factory):
    B, G = Category.BILLING, Category.GENERAL
    run = factory({"c1": (B, (B, G, B)), "c2": (G, B)})
    with RunHistory(database_url) as history:
        history.upgrade()
        history.save(run)

    with _connection(database_url) as connection:
        connection.execute(text("DELETE FROM runs WHERE id = :id"), {"id": str(run.id)})
        case_results = connection.execute(text("SELECT COUNT(*) FROM case_results")).scalar_one()
        votes = connection.execute(text("SELECT COUNT(*) FROM case_votes")).scalar_one()

    assert (case_results, votes) == (0, 0)


def test_the_migrations_create_the_tables_the_orm_declares(database_url):
    _migrated(database_url)

    with _connection(database_url) as connection:
        differences = compare_metadata(MigrationContext.configure(connection), Base.metadata)

    assert differences == []


def _shape(url: str) -> dict[str, object]:
    """Each table's columns with their nullability, primary key and foreign keys.

    Types are left out: `success` is BOOLEAN where the legacy schema said
    INTEGER, and SQLite stores both as 0 or 1. A primary key column counts as
    not null, which SQLite only enforces when told to.
    """
    with _connection(url) as connection:
        schema = inspect(connection)
        shape: dict[str, object] = {}
        for table in ("runs", "case_results"):
            key = schema.get_pk_constraint(table)["constrained_columns"]
            shape[table] = (
                [(column["name"], column["nullable"] and column["name"] not in key) for column in schema.get_columns(table)],
                key,
                [
                    (foreign["constrained_columns"], foreign["referred_table"], foreign["referred_columns"], foreign["options"])
                    for foreign in schema.get_foreign_keys(table)
                ],
            )
        return shape


def test_the_initial_migration_creates_the_legacy_schema(tmp_path):
    legacy = tmp_path / "legacy.db"
    with closing(sqlite3.connect(legacy)) as connection:
        connection.executescript(LEGACY_SCHEMA)
    migrated = f"sqlite:///{tmp_path / 'migrated.db'}"
    _migrated_to(migrated, "0001")

    assert _shape(migrated) == _shape(f"sqlite:///{legacy}")


def test_upgrade_adopts_a_history_created_before_migrations_and_keeps_its_runs(tmp_path):
    path = tmp_path / "eval.db"
    run_id = uuid.uuid4()
    with closing(sqlite3.connect(path)) as connection:
        connection.executescript(LEGACY_SCHEMA)
        connection.execute(
            "INSERT INTO runs VALUES (?, ?, ?, ?, ?, ?, ?)",
            (str(run_id), "2026-03-01T09:30:00.250000+00:00", "qwen2.5:7b", 2, "prompt-hash", "dataset-hash", None),
        )
        connection.execute(
            "INSERT INTO case_results VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (str(run_id), "billing-001", "billing", "technical", "Expected.", "Predicted.", 0, "hard", 812.5, 300, 40, 3),
        )
        connection.commit()

    with RunHistory(f"sqlite:///{path}") as history:
        history.upgrade()
        stored = history.latest_run()

    assert stored == Run(
        id=run_id,
        timestamp=datetime(2026, 3, 1, 9, 30, 0, 250000, tzinfo=UTC),
        model="qwen2.5:7b",
        prompt_version=2,
        prompt_hash="prompt-hash",
        dataset_hash="dataset-hash",
        judge_model=None,
        result_cases=[
            CaseResult(
                case_id="billing-001",
                run_id=run_id,
                expected_category=Category.BILLING,
                expected_summary="Expected.",
                predicted_summary="Predicted.",
                difficulty=Difficulty.HARD,
                votes=(Vote(category=Category.TECHNICAL, latency_ms=812.5, input_tokens=300, output_tokens=40),),
                judge_score=3,
            )
        ],
    )


def test_upgrade_keeps_the_runs_stored_before_the_dataset_hash_rename(database_url):
    _migrated_to(database_url, "0001")
    run_id = uuid.uuid4()
    with _connection(database_url) as connection:
        connection.execute(
            text(
                "INSERT INTO runs (id, timestamp, model, prompt_version, prompt_hash, dataset_version, judge_model) "
                "VALUES (:id, '2026-03-01T09:30:00+00:00', 'qwen2.5:7b', 1, 'prompt-hash', 'dataset-hash', 'judge')"
            ),
            {"id": str(run_id)},
        )
        connection.execute(
            text(
                "INSERT INTO case_results VALUES "
                "(:run_id, 'account-001', 'account', 'account', 'Expected.', 'Predicted.', :success, 'easy', 90.0, 10, 5, 4)"
            ),
            {"run_id": str(run_id), "success": True},
        )

    with RunHistory(database_url) as history:
        history.upgrade()
        stored = history.latest_run()

    assert stored == Run(
        id=run_id,
        timestamp=datetime(2026, 3, 1, 9, 30, tzinfo=UTC),
        model="qwen2.5:7b",
        prompt_version=1,
        prompt_hash="prompt-hash",
        dataset_hash="dataset-hash",
        judge_model="judge",
        result_cases=[
            CaseResult(
                case_id="account-001",
                run_id=run_id,
                expected_category=Category.ACCOUNT,
                expected_summary="Expected.",
                predicted_summary="Predicted.",
                difficulty=Difficulty.EASY,
                votes=(Vote(category=Category.ACCOUNT, latency_ms=90.0, input_tokens=10, output_tokens=5),),
                judge_score=4,
            )
        ],
    )


def test_upgrade_keeps_the_runs_stored_before_runs_had_a_suite(database_url):
    _migrated_to(database_url, "0002")
    run_id = uuid.uuid4()
    with _connection(database_url) as connection:
        connection.execute(
            text(
                "INSERT INTO runs (id, timestamp, model, prompt_version, prompt_hash, dataset_hash, judge_model) "
                "VALUES (:id, '2026-03-01T09:30:00+00:00', 'qwen2.5:7b', 1, 'prompt-hash', 'dataset-hash', NULL)"
            ),
            {"id": str(run_id)},
        )
        connection.execute(
            text(
                "INSERT INTO case_results VALUES "
                "(:run_id, 'account-001', 'account', 'account', 'Expected.', 'Predicted.', :success, 'easy', 90.0, 10, 5, NULL)"
            ),
            {"run_id": str(run_id), "success": True},
        )

    with RunHistory(database_url) as history:
        history.upgrade()
        stored = history.latest_run()

    assert stored is not None
    assert (stored.id, stored.model, stored.dataset_hash) == (run_id, "qwen2.5:7b", "dataset-hash")
    assert (stored.suite, stored.suite_version, stored.variant_fingerprint, stored.provider, stored.source_commit) == (
        None,
        None,
        None,
        None,
        None,
    )


def test_upgrade_keeps_the_runs_stored_before_runs_had_a_price(database_url):
    _migrated_to(database_url, "0003")
    run_id = uuid.uuid4()
    with _connection(database_url) as connection:
        connection.execute(
            text(
                "INSERT INTO runs (id, timestamp, model, prompt_version, prompt_hash, dataset_hash, suite, provider) "
                "VALUES (:id, '2026-03-01T09:30:00+00:00', 'qwen2.5:7b', 1, 'prompt-hash', 'dataset-hash', "
                "'email-triage', 'ollama')"
            ),
            {"id": str(run_id)},
        )
        connection.execute(
            text(
                "INSERT INTO case_results VALUES "
                "(:run_id, 'account-001', 'account', 'account', 'Expected.', 'Predicted.', :success, 'easy', 90.0, 10, 5, NULL)"
            ),
            {"run_id": str(run_id), "success": True},
        )

    with RunHistory(database_url) as history:
        history.upgrade()
        stored = history.latest_run()

    assert stored is not None
    assert (stored.id, stored.suite, stored.provider) == (run_id, "email-triage", "ollama")
    assert stored.price is None
    assert (stored.result_cases[0].votes[0].latency_ms, stored.result_cases[0].votes[0].input_tokens) == (90.0, 10)


def test_upgrade_gives_each_case_stored_before_repeats_its_one_execution_as_its_vote(database_url):
    _migrated_to(database_url, "0004")
    run_id = uuid.uuid4()
    with _connection(database_url) as connection:
        connection.execute(
            text(
                "INSERT INTO runs (id, timestamp, model, prompt_version, prompt_hash, dataset_hash) "
                "VALUES (:id, '2026-03-01T09:30:00+00:00', 'claude-haiku-5-5', 1, 'prompt-hash', 'dataset-hash')"
            ),
            {"id": str(run_id)},
        )
        connection.execute(
            text(
                "INSERT INTO case_results VALUES "
                "(:run_id, 'account-001', 'account', 'account', 'Expected.', 'Predicted.', :passed, 'easy', 90.0, 10, 5, NULL), "
                "(:run_id, 'billing-001', 'billing', 'general', 'Expected.', 'Predicted.', :failed, 'hard', 120.0, 12, 6, NULL)"
            ),
            {"run_id": str(run_id), "passed": True, "failed": False},
        )

    with RunHistory(database_url) as history:
        history.upgrade()
        stored = history.latest_run()
        [summary] = history.summaries(limit=1)

    assert stored is not None
    assert [case.votes for case in stored.result_cases] == [
        (Vote(category=Category.ACCOUNT, latency_ms=90.0, input_tokens=10, output_tokens=5),),
        (Vote(category=Category.GENERAL, latency_ms=120.0, input_tokens=12, output_tokens=6),),
    ]
    assert [(case.success, case.flaky) for case in stored.result_cases] == [(True, False), (False, False)]
    assert (summary.accuracy, summary.avg_latency_ms) == (0.5, 105.0)


def test_upgrade_marks_every_run_stored_before_incomplete_runs_as_complete(database_url):
    _migrated_to(database_url, "0005")
    with _connection(database_url) as connection:
        connection.execute(
            text(
                "INSERT INTO runs (id, timestamp, model, prompt_version, prompt_hash, dataset_hash) "
                "VALUES (:id, '2026-03-01T09:30:00+00:00', 'qwen2.5:7b', 1, 'prompt-hash', 'dataset-hash')"
            ),
            {"id": str(uuid.uuid4())},
        )

    with RunHistory(database_url) as history:
        history.upgrade()
        stored = history.latest_run()

    assert stored is not None
    assert stored.complete is True


def test_upgrade_keeps_the_judge_scores_stored_before_they_were_named_after_the_judge(database_url):
    _migrated_to(database_url, "0006")
    run_id = uuid.uuid4()
    with _connection(database_url) as connection:
        connection.execute(
            text(
                "INSERT INTO runs (id, timestamp, model, prompt_version, prompt_hash, dataset_hash, judge_model) "
                "VALUES (:id, '2026-03-01T09:30:00+00:00', 'qwen2.5:7b', 1, 'prompt-hash', 'dataset-hash', 'qwen2.5:7b')"
            ),
            {"id": str(run_id)},
        )
        connection.execute(
            text(
                "INSERT INTO case_results (run_id, case_id, expected_category, expected_summary, predicted_summary, "
                "success, flaky, difficulty, summary_score) "
                "VALUES (:run_id, 'billing-001', 'billing', 'Expected.', 'Predicted.', :passed, :steady, 'easy', 4)"
            ),
            {"run_id": str(run_id), "passed": True, "steady": False},
        )
        connection.execute(
            text("INSERT INTO case_votes (run_id, case_id, repeat, category) VALUES (:run_id, 'billing-001', 1, 'billing')"),
            {"run_id": str(run_id)},
        )

    with RunHistory(database_url) as history:
        history.upgrade()
        stored = history.latest_run()
        [summary] = history.summaries(limit=1)

    assert stored is not None
    assert stored.result_cases[0].judge_score == 4
    assert summary.judge_mean == 4.0


def test_upgrading_an_upgraded_history_changes_nothing(database_url, factory):
    run = factory({"c1": (Category.ACCOUNT, Category.ACCOUNT)})
    with RunHistory(database_url) as history:
        history.upgrade()
        history.save(run)

    with RunHistory(database_url) as history:
        history.upgrade()
        stored = history.latest_run()

    assert stored == run


def test_a_database_a_newer_version_migrated_is_refused_without_advising_an_upgrade(database_url):
    _migrated(database_url)
    with _connection(database_url) as connection:
        connection.execute(text("UPDATE alembic_version SET version_num = 'from-a-newer-version'"))

    with RunHistory(database_url) as history:
        with pytest.raises(RunHistoryError, match="newer version") as reading:
            history.latest_run()
        with pytest.raises(RunHistoryError, match="newer version") as upgrading:
            history.upgrade()

    assert not isinstance(reading.value, RunHistoryNotMigratedError)
    assert not isinstance(upgrading.value, RunHistoryNotMigratedError)
