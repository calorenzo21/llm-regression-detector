"""A Run as the files record it: the Baseline file, and the gate's JSON report, which Promotion reads."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, computed_field

from .metrics import accuracy, category_scores, footprint, judge_mean
from .models import CaseOutcome, Category, CategoryScore, Footprint, GateStatus, Price, Run
from .suite import Parameters, Provider, Suite, Variant


class SuiteRecord(BaseModel):
    """The Suite a Run measured, by name and version."""

    model_config = ConfigDict(frozen=True)

    name: str
    version: str

    @classmethod
    def of(cls, suite: Suite) -> "SuiteRecord":
        return cls(name=suite.name, version=suite.version)


class VariantRecord(BaseModel):
    """The Variant a Run evaluated, as declared, and its fingerprint."""

    model_config = ConfigDict(frozen=True)

    prompt_file: str
    provider: Provider
    model: str
    parameters: Parameters
    # The Price its Estimated cost was estimated at; None when it declared none, or the record predates Footprints
    price: Price | None = None
    fingerprint: str

    @classmethod
    def of(cls, variant: Variant) -> "VariantRecord":
        return cls(
            prompt_file=variant.prompt_file,
            provider=variant.provider,
            model=variant.model,
            parameters=variant.parameters,
            price=variant.price,
            fingerprint=variant.fingerprint,
        )


class RunRecord(BaseModel):
    """A Run of a Variant against a Suite, as the Baseline file records it.

    Its accuracy, per-category scores, Judge mean and Footprint are derived
    from its cases, so a file holds them for its readers and a read derives
    them again.
    """

    model_config = ConfigDict(frozen=True)

    run_id: UUID
    created_at: datetime
    # The commit the Run evaluated; None outside a git repository
    source_commit: str | None
    suite: SuiteRecord
    variant: VariantRecord
    # False for an Incomplete run, which Promotion refuses. A Baseline file leaves it out: a Baseline is complete.
    complete: bool = True
    cases: tuple[CaseOutcome, ...]

    @classmethod
    def of_run(cls, run: Run, suite: Suite, variant: Variant) -> "RunRecord":
        """The record of `run`, a Run of `variant` against `suite`."""
        outcome_fields = set(CaseOutcome.model_fields)
        return cls(
            run_id=run.id,
            created_at=run.timestamp,
            source_commit=run.source_commit,
            suite=SuiteRecord.of(suite),
            variant=VariantRecord.of(variant),
            complete=run.complete,
            cases=tuple(CaseOutcome.model_validate(case.model_dump(include=outcome_fields)) for case in run.result_cases),
        )

    @computed_field  # type: ignore[prop-decorator]
    @property
    def accuracy(self) -> float:
        return accuracy(self.cases)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def categories(self) -> dict[Category, CategoryScore]:
        """Each category the cases expect, in the order Category declares them."""
        present = {case.expected_category for case in self.cases}
        return category_scores(self.cases, [category for category in Category if category in present])

    @computed_field  # type: ignore[prop-decorator]
    @property
    def judge_mean(self) -> float | None:
        """The mean of the Judge's scores over the cases it scored; None when it scored none, or the Suite has no Judge."""
        return judge_mean(self.cases)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def footprint(self) -> Footprint:
        return footprint(self.cases, self.variant.price)


class GatedRun(BaseModel):
    """A Candidate run and the Gate status it got, as the gate's JSON report, the Run file Promotion reads, records them."""

    model_config = ConfigDict(frozen=True)

    # None when the gate had no comparable Baseline to compare it with
    status: GateStatus | None
    candidate: RunRecord
