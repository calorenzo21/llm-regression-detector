"""The migrations, on SQLite and on Postgres: the schema they create and the databases they adopt."""

import sqlite3
import uuid
from collections.abc import Iterator
from contextlib import closing, contextmanager
from datetime import UTC, datetime

import pytest
from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext
from sqlalchemy import Connection, inspect, text

from regression_detector.db.engine import make_engine
from regression_detector.db.tables import Base
from regression_detector.domain.models import CaseResult, Category, Difficulty, EvalRun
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


@contextmanager
def _connection(url: str) -> Iterator[Connection]:
    """A connection to the database at `url`, past the repository, committed on exit."""
    engine = make_engine(url)
    try:
        with engine.begin() as connection:
            yield connection
    finally:
        engine.dispose()


def test_deleting_a_run_deletes_its_case_results(database_url, factory):
    run = factory({"c1": (Category.BILLING, Category.BILLING), "c2": (Category.GENERAL, Category.BILLING)})
    with RunHistory(database_url) as history:
        history.upgrade()
        history.save(run)

    with _connection(database_url) as connection:
        connection.execute(text("DELETE FROM runs WHERE id = :id"), {"id": str(run.id)})
        orphans = connection.execute(text("SELECT COUNT(*) FROM case_results")).scalar_one()

    assert orphans == 0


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
    _migrated(migrated)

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

    assert stored == EvalRun(
        id=run_id,
        timestamp=datetime(2026, 3, 1, 9, 30, 0, 250000, tzinfo=UTC),
        model="qwen2.5:7b",
        prompt_version=2,
        prompt_hash="prompt-hash",
        dataset_version="dataset-hash",
        judge_model=None,
        result_cases=[
            CaseResult(
                case_id="billing-001",
                run_id=run_id,
                expected_category=Category.BILLING,
                predicted_category=Category.TECHNICAL,
                expected_summary="Expected.",
                predicted_summary="Predicted.",
                success=False,
                difficulty=Difficulty.HARD,
                latency_ms=812.5,
                input_tokens=300,
                output_tokens=40,
                summary_score=3,
            )
        ],
    )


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
