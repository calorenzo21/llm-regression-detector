"""Run history through its repository, on SQLite and on Postgres."""

import re
from collections.abc import Iterator
from datetime import UTC, datetime

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool

from regression_detector.domain.models import Category
from regression_detector.exceptions import RunHistoryError, RunHistoryNotMigratedError
from regression_detector.repositories.run_history import RunHistory

B, T = Category.BILLING, Category.TECHNICAL


@pytest.fixture
def history(database_url: str) -> Iterator[RunHistory]:
    """Run history in an empty, migrated database."""
    with RunHistory(database_url) as history:
        history.upgrade()
        yield history


def test_a_saved_run_reads_back_unchanged(history, factory):
    run = factory({"c1": (B, B), "c2": (T, B)})

    history.save(run)

    assert history.latest_run() == run


def test_a_run_of_a_suite_reads_back_with_its_suite_variant_and_source_commit(history, factory):
    run = factory({"c1": (B, B)}).model_copy(
        update={
            "suite": "email-triage",
            "suite_version": "suite-version",
            "variant_fingerprint": "variant-fingerprint",
            "provider": "ollama",
            "source_commit": "c0ffee",
        }
    )

    history.save(run)

    assert history.latest_run() == run


def _at(run, day: int):
    return run.model_copy(update={"timestamp": datetime(2026, 1, day, tzinfo=UTC)})


def test_the_latest_run_goes_by_timestamp_not_by_the_order_of_saving(history, factory):
    history.save(_at(factory({"c1": (B, B)}, prompt_version=2), day=2))
    history.save(_at(factory({"c1": (B, B)}, prompt_version=1), day=1))

    assert history.latest_run().prompt_version == 2


def test_an_empty_history_has_no_latest_run_and_no_summaries(history):
    assert history.latest_run() is None
    assert history.summaries(limit=20) == []


def test_summaries_derive_accuracy_and_averages_from_the_case_results(history, factory):
    run = factory({"c1": (B, B), "c2": (T, B), "c3": (T, T), "c4": (B, B)})
    scores = [5, 4, 2, None]
    cases = [case.model_copy(update={"summary_score": score}) for case, score in zip(run.result_cases, scores, strict=True)]
    history.save(run.model_copy(update={"result_cases": cases}))

    [summary] = history.summaries(limit=20)

    assert summary.id == run.id
    assert summary.accuracy == 0.75
    assert summary.avg_summary_score == pytest.approx(11 / 3)
    assert summary.avg_latency_ms == 100.0


def test_summaries_are_the_latest_runs_the_oldest_first(history, factory):
    for day in (3, 1, 4, 2):
        history.save(_at(factory({"c1": (B, B)}, prompt_version=day), day=day))

    summaries = history.summaries(limit=3)

    assert [summary.prompt_version for summary in summaries] == [2, 3, 4]


def test_a_prompt_whose_version_was_stored_with_other_content_conflicts(history, factory):
    history.save(factory({"c1": (B, B)}, prompt_version=1, prompt_hash="original"))
    history.save(factory({"c1": (B, B)}, prompt_version=2, prompt_hash="other-version"))

    edited = factory({"c1": (B, B)}, prompt_version=1, prompt_hash="edited")
    unchanged = factory({"c1": (B, B)}, prompt_version=1, prompt_hash="original")
    new_version = factory({"c1": (B, B)}, prompt_version=3, prompt_hash="edited")

    assert history.find_prompt_hash_conflict(edited) == "original"
    assert history.find_prompt_hash_conflict(unchanged) is None
    assert history.find_prompt_hash_conflict(new_version) is None


def test_a_database_without_migrations_is_refused_before_any_query(database_url, factory):
    with RunHistory(database_url) as history, pytest.raises(RunHistoryNotMigratedError, match="not at the latest migration"):
        history.save(factory({"c1": (B, B)}))


def test_an_unreachable_database_fails_without_revealing_its_password():
    # Nothing listens on port 1, so the connection is refused at once
    with (
        RunHistory("postgresql+psycopg://detector:s3cret@127.0.0.1:1/history") as history,
        pytest.raises(RunHistoryError, match=re.escape("detector:***@127.0.0.1:1/history")) as raised,
    ):
        history.latest_run()

    assert "s3cret" not in str(raised.value)


@pytest.mark.postgres
@pytest.mark.parametrize("database_url", ["postgres"], indirect=True)
def test_closing_the_history_closes_its_connections(database_url, factory):
    with RunHistory(database_url) as history:
        history.upgrade()
        history.save(factory({"c1": (B, B)}))
        history.latest_run()

    observer = create_engine(database_url, poolclass=NullPool)
    with observer.connect() as connection:
        others = connection.execute(
            text("SELECT COUNT(*) FROM pg_stat_activity WHERE datname = current_database() AND pid <> pg_backend_pid()")
        ).scalar_one()
    observer.dispose()

    assert others == 0
