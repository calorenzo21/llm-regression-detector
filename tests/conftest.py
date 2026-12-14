"""Shared fixtures: factories of synthetic Runs, which never touch an LLM."""

import uuid
from datetime import UTC, datetime

import pytest

from regression_detector.domain.models import CaseResult, Category, Difficulty, Run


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


@pytest.fixture
def factory():
    return make_run
