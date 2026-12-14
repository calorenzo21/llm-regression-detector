"""Run history's ORM tables: a row per Run, and a row per case result, deleted with its Run.

A change here needs a migration in `migrations/versions/`.
"""

from __future__ import annotations

from sqlalchemy import ForeignKey, MetaData, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    # Named constraints, so that later migrations can alter them on SQLite too
    metadata = MetaData(
        naming_convention={
            "ix": "ix_%(column_0_label)s",
            "uq": "uq_%(table_name)s_%(column_0_name)s",
            "ck": "ck_%(table_name)s_%(constraint_name)s",
            "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
            "pk": "pk_%(table_name)s",
        }
    )
    type_annotation_map = {str: Text}  # noqa: RUF012 (SQLAlchemy reads it as a class attribute)


class RunRow(Base):
    """A stored Run, without its cases."""

    __tablename__ = "runs"

    # The Run's UUID
    id: Mapped[str] = mapped_column(primary_key=True)
    # ISO 8601, which sorts chronologically as text while every Run is in UTC
    timestamp: Mapped[str]
    model: Mapped[str]
    # The prompt's declared version, and the hash of its content, which can't lie
    prompt_version: Mapped[int]
    prompt_hash: Mapped[str]
    # The hash of the Golden dataset
    dataset_hash: Mapped[str]
    # None when the Run had no Judge
    judge_model: Mapped[str | None]
    # A Run of a Suite: the Suite, its version, the Variant's fingerprint and
    # provider, and the commit it ran on. None for the Runs that predate Suites.
    suite: Mapped[str | None]
    suite_version: Mapped[str | None]
    variant_fingerprint: Mapped[str | None]
    provider: Mapped[str | None]
    source_commit: Mapped[str | None]
    # The Variant's Price in USD per million tokens. None when it declared none,
    # and for the Runs that predate Prices.
    price_input_usd_per_mtok: Mapped[float | None]
    price_output_usd_per_mtok: Mapped[float | None]

    case_results: Mapped[list[CaseResultRow]] = relationship(
        cascade="all, delete-orphan",
        # The database deletes them, through the foreign key's ON DELETE CASCADE
        passive_deletes=True,
        order_by="CaseResultRow.case_id",
    )


class CaseResultRow(Base):
    """One case's result within a stored Run."""

    __tablename__ = "case_results"

    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id", ondelete="CASCADE"), primary_key=True)
    case_id: Mapped[str] = mapped_column(primary_key=True)
    expected_category: Mapped[str]
    predicted_category: Mapped[str]
    expected_summary: Mapped[str]
    predicted_summary: Mapped[str]
    success: Mapped[bool]
    difficulty: Mapped[str]
    latency_ms: Mapped[float | None]
    input_tokens: Mapped[int | None]
    output_tokens: Mapped[int | None]
    # The Judge's score from 1 to 5; None when the case wasn't judged
    summary_score: Mapped[int | None]
