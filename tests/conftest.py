"""Shared fixtures: factories of synthetic Runs, which never touch an LLM."""

import uuid
from datetime import UTC, datetime

import pytest

from regression_detector.domain.models import CaseOutcome, CaseResult, Category, Difficulty, Run
from regression_detector.domain.records import RunRecord, SuiteRecord, VariantRecord
from regression_detector.domain.suite import Parameters, Provider


def make_case(
    run_id,
    case_id: str,
    expected: Category,
    predicted: Category,
    difficulty: Difficulty = Difficulty.EASY,
    summary_score: int | None = None,
) -> CaseResult:
    return CaseResult(
        case_id=case_id,
        run_id=run_id,
        expected_category=expected,
        predicted_category=predicted,
        expected_summary="Expected summary.",
        predicted_summary="Predicted summary.",
        success=(expected == predicted),
        difficulty=difficulty,
        latency_ms=100.0,
        input_tokens=50,
        output_tokens=20,
        summary_score=summary_score,
    )


def make_run(
    outcomes: dict[str, tuple[Category, Category]],
    dataset_hash="hash-dataset",
    prompt_version=1,
    prompt_hash="hash-prompt",
    model="test-model",
    summary_score: int | None = None,
) -> Run:
    """outcomes: {case_id: (expected, predicted)}. The Judge scored every case `summary_score`."""
    run_id = uuid.uuid4()
    return Run(
        id=run_id,
        timestamp=datetime.now(UTC),
        model=model,
        prompt_version=prompt_version,
        prompt_hash=prompt_hash,
        dataset_hash=dataset_hash,
        result_cases=[make_case(run_id, cid, exp, pred, summary_score=summary_score) for cid, (exp, pred) in outcomes.items()],
    )


def make_record(
    outcomes: dict[str, tuple[Category, Category]],
    suite_version: str = "suite-version",
    fingerprint: str = "variant-fingerprint",
    model: str = "test-model",
    source_commit: str | None = None,
) -> RunRecord:
    """A Run as the Baseline file records it. outcomes: {case_id: (expected, predicted)}."""
    return RunRecord(
        run_id=uuid.uuid4(),
        created_at=datetime(2026, 1, 1, tzinfo=UTC),
        source_commit=source_commit,
        suite=SuiteRecord(name="email-triage", version=suite_version),
        variant=VariantRecord(
            prompt_file="prompts/classifier_v1.yaml",
            provider=Provider.OLLAMA,
            model=model,
            parameters=Parameters(),
            fingerprint=fingerprint,
        ),
        cases=tuple(
            CaseOutcome(
                case_id=case_id,
                expected_category=expected,
                predicted_category=predicted,
                success=expected == predicted,
                difficulty=Difficulty.EASY,
            )
            for case_id, (expected, predicted) in outcomes.items()
        ),
    )


@pytest.fixture
def factory():
    return make_run


@pytest.fixture
def record_factory():
    return make_record
