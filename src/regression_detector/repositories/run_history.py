"""Run history in a SQL database: every stored Run with its case results and their votes."""

from collections.abc import Iterator
from contextlib import contextmanager
from types import TracebackType
from typing import Self

from sqlalchemy import Float, Integer, cast, func, select, true
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, selectinload

from ..db import migrations
from ..db.engine import make_engine
from ..db.tables import CaseResultRow, CaseVoteRow, RunRow
from ..domain.models import CaseResult, Price, Run, RunSummary
from ..exceptions import RunHistoryError, RunHistoryNotMigratedError


class RunHistory:
    """Every stored Run, in the database at a SQLAlchemy URL: SQLite by default, or Postgres.

    Each call runs in a session of its own, closed before the call returns.
    Close the history, or use it as a context manager, to close its connections.
    Every call but `upgrade` first checks that the database is at the latest
    migration, and raises RunHistoryNotMigratedError when it isn't.
    """

    def __init__(self, url: str) -> None:
        self._engine = make_engine(url)
        # The URL for messages, with its password masked
        self._url = self._engine.url.render_as_string(hide_password=True)
        self._at_latest_migration = False

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.close()

    def close(self) -> None:
        self._engine.dispose()

    def upgrade(self) -> str:
        """Apply the migrations the database is missing, and return the latest revision."""
        with self._translated_errors():
            self._refuse_a_newer_revision(migrations.current_revision(self._engine))
            revision = migrations.upgrade(self._engine)
        self._at_latest_migration = True
        return revision

    def check_migrated(self) -> None:
        """Raise RunHistoryNotMigratedError unless the database is at the latest migration, before any work it would waste."""
        with self._translated_errors():
            self._require_latest_migration()

    def save(self, run: Run) -> None:
        """Store `run` with its case results and their votes, all or nothing."""
        with self._session() as session:
            session.add(_to_row(run))

    def latest_run(self) -> Run | None:
        """The most recent stored Run, or None when none is stored."""
        with self._session() as session:
            row = session.scalars(
                select(RunRow)
                .options(selectinload(RunRow.case_results).selectinload(CaseResultRow.votes))
                .order_by(RunRow.timestamp.desc())
                .limit(1)
            ).first()
            return _to_run(row) if row is not None else None

    def summaries(self, limit: int, only_complete: bool = False) -> list[RunSummary]:
        """The latest `limit` stored Runs without their cases, the oldest first; `only_complete` leaves out Incomplete runs.

        Accuracy, the Judge mean and the mean latency are derived from the case
        results and their votes by the query, never stored, so they have one
        source of truth. The mean latency is every call's: each vote is one.
        """
        # Averaged apart from the cases, which a join with the votes would repeat once per vote
        latency = (
            select(CaseVoteRow.run_id, cast(func.avg(CaseVoteRow.latency_ms), Float).label("avg_latency_ms"))
            .group_by(CaseVoteRow.run_id)
            .subquery()
        )
        statement = (
            select(
                RunRow.id,
                RunRow.timestamp,
                RunRow.model,
                RunRow.prompt_version,
                RunRow.prompt_hash,
                # Postgres averages neither booleans nor integers into a float
                cast(func.avg(cast(CaseResultRow.success, Integer)), Float).label("accuracy"),
                # Over the cases the Judge scored: AVG skips a NULL
                cast(func.avg(CaseResultRow.judge_score), Float).label("judge_mean"),
                latency.c.avg_latency_ms,
                RunRow.complete,
            )
            .join(RunRow.case_results)
            .outerjoin(latency, latency.c.run_id == RunRow.id)
            .where(RunRow.complete if only_complete else true())
            .group_by(RunRow.id, latency.c.avg_latency_ms)
            .order_by(RunRow.timestamp.desc())
            .limit(limit)
        )
        with self._session() as session:
            rows = session.execute(statement).mappings().all()
        return [RunSummary.model_validate(dict(row)) for row in reversed(rows)]

    @contextmanager
    def _session(self) -> Iterator[Session]:
        """A session in a transaction, committed when the block succeeds and rolled back otherwise."""
        with self._translated_errors():
            self._require_latest_migration()
            with Session(self._engine) as session, session.begin():
                yield session

    def _require_latest_migration(self) -> None:
        if self._at_latest_migration:
            return
        current, latest = migrations.current_revision(self._engine), migrations.latest_revision()
        if current != latest:
            self._refuse_a_newer_revision(current)
            at = f"revision {current}" if current is not None else "no revision"
            raise RunHistoryNotMigratedError(f"Run history at {self._url} is at {at}, not at the latest migration, {latest}.")
        self._at_latest_migration = True

    def _refuse_a_newer_revision(self, current: str | None) -> None:
        """No upgrade helps a database at a revision this code lacks: only a newer version of the code can use it."""
        if current is not None and not migrations.is_known(current):
            raise RunHistoryError(
                f"Run history at {self._url} is at revision {current}, which a newer version of the detector "
                "migrated it to. Use that version, or another database."
            )

    @contextmanager
    def _translated_errors(self) -> Iterator[None]:
        """Turn the driver's errors, such as a refused connection, into RunHistoryError."""
        try:
            yield
        except DBAPIError as error:
            raise RunHistoryError(f"Run history at {self._url} failed: {error.orig}") from error


def _to_row(run: Run) -> RunRow:
    return RunRow(
        id=str(run.id),
        timestamp=run.timestamp.isoformat(),
        model=run.model,
        prompt_version=run.prompt_version,
        prompt_hash=run.prompt_hash,
        dataset_hash=run.dataset_hash,
        judge_model=run.judge_model,
        suite=run.suite,
        suite_version=run.suite_version,
        variant_fingerprint=run.variant_fingerprint,
        provider=run.provider,
        source_commit=run.source_commit,
        price_input_usd_per_mtok=run.price.input_usd_per_mtok if run.price is not None else None,
        price_output_usd_per_mtok=run.price.output_usd_per_mtok if run.price is not None else None,
        complete=run.complete,
        case_results=[_to_case_row(case) for case in run.result_cases],
    )


def _to_case_row(case: CaseResult) -> CaseResultRow:
    """The case's row, with its success and flaky flags, and a row per vote numbered from 1. Its prediction is derived."""
    return CaseResultRow(
        **case.model_dump(mode="json", exclude={"predicted_category", "votes"}),
        votes=[CaseVoteRow(repeat=number, **vote.model_dump(mode="json")) for number, vote in enumerate(case.votes, start=1)],
    )


def _to_run(row: RunRow) -> Run:
    return Run.model_validate(
        {
            "id": row.id,
            "timestamp": row.timestamp,
            "model": row.model,
            "prompt_version": row.prompt_version,
            "prompt_hash": row.prompt_hash,
            "dataset_hash": row.dataset_hash,
            "judge_model": row.judge_model,
            "suite": row.suite,
            "suite_version": row.suite_version,
            "variant_fingerprint": row.variant_fingerprint,
            "provider": row.provider,
            "source_commit": row.source_commit,
            "price": _to_price(row),
            "complete": row.complete,
            "result_cases": [CaseResult.model_validate(case, from_attributes=True) for case in row.case_results],
        }
    )


def _to_price(row: RunRow) -> Price | None:
    """The Run's Price, stored as two columns that are both set or both None."""
    if row.price_input_usd_per_mtok is None or row.price_output_usd_per_mtok is None:
        return None
    return Price(input_usd_per_mtok=row.price_input_usd_per_mtok, output_usd_per_mtok=row.price_output_usd_per_mtok)
