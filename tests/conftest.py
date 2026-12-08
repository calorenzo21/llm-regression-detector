"""Fixtures compartidas: fábricas de runs sintéticos, sin tocar ningún LLM."""
import uuid
from datetime import datetime, timezone

import pytest

from regression_detector.models import CaseResult, Category, Difficulty, EvalRun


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
        expected_summary="resumen esperado",
        predicted_summary="resumen predicho",
        success=(expected == predicted),
        difficulty=difficulty,
        latency_ms=100.0,
        input_tokens=50,
        output_tokens=20,
        summary_score=summary_score,
    )


def make_run(outcomes: dict[str, tuple[Category, Category]], dataset_version="hash-dataset",
             prompt_version=1, prompt_hash="hash-prompt", model="test-model") -> EvalRun:
    """outcomes: {case_id: (expected, predicted)}"""
    run_id = uuid.uuid4()
    return EvalRun(
        id=run_id,
        timestamp=datetime.now(timezone.utc),
        model=model,
        prompt_version=prompt_version,
        prompt_hash=prompt_hash,
        dataset_version=dataset_version,
        result_cases=[
            make_case(run_id, cid, exp, pred) for cid, (exp, pred) in outcomes.items()
        ],
    )


@pytest.fixture
def factory():
    return make_run
