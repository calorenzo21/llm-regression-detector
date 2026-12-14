"""A Run as the files record it: the Baseline file, and the gate's JSON report, which Promotion reads."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, computed_field

from .metrics import accuracy, category_scores
from .models import CaseOutcome, Category, CategoryScore, GateStatus, Run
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
    fingerprint: str

    @classmethod
    def of(cls, variant: Variant) -> "VariantRecord":
        return cls(
            prompt_file=variant.prompt_file,
            provider=variant.provider,
            model=variant.model,
            parameters=variant.parameters,
            fingerprint=variant.fingerprint,
        )


class RunRecord(BaseModel):
    """A Run of a Variant against a Suite, as the Baseline file records it.

    Its accuracy and per-category scores are derived from its cases, so a file
    holds them for its readers and a read derives them again.
    """

    model_config = ConfigDict(frozen=True)

    run_id: UUID
    created_at: datetime
    # The commit the Run evaluated; None outside a git repository
    source_commit: str | None
    suite: SuiteRecord
    variant: VariantRecord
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


class GatedRun(BaseModel):
    """A Candidate run and the Gate status it got, as the gate's JSON report, the Run file Promotion reads, records them."""

    model_config = ConfigDict(frozen=True)

    candidate: RunRecord
    # None when the gate had no comparable Baseline to compare it with
    status: GateStatus | None
