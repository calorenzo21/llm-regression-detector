"""Shared fixtures: factories of synthetic Runs, which never touch an LLM."""

import uuid
from collections.abc import Sequence
from datetime import UTC, datetime

import pytest

from regression_detector.domain.models import CallStats, CaseOutcome, CaseResult, Category, Difficulty, Price, Run, Vote
from regression_detector.domain.records import RunRecord, SuiteRecord, VariantRecord
from regression_detector.domain.suite import Parameters, Provider

# What a case predicted: one repeat's category, or each repeat's category in order
Predicted = Category | tuple[Category, ...]


def votes_of(predicted: Predicted, call: CallStats | None = None) -> tuple[Vote, ...]:
    """The votes of a case that predicted `predicted`, each repeat's call measuring `call`, or nothing without it."""
    categories = predicted if isinstance(predicted, tuple) else (predicted,)
    # CallStats names its figures as a vote records them
    return tuple(Vote(category=category, **(call.model_dump() if call is not None else {})) for category in categories)


CALL = CallStats(latency_ms=100.0, input_tokens=50, output_tokens=20)


def make_case(
    run_id,
    case_id: str,
    expected: Category,
    predicted: Predicted,
    difficulty: Difficulty = Difficulty.EASY,
    judge_score: int | None = None,
) -> CaseResult:
    return CaseResult(
        case_id=case_id,
        run_id=run_id,
        expected_category=expected,
        expected_summary="Expected summary.",
        predicted_summary="Predicted summary.",
        difficulty=difficulty,
        votes=votes_of(predicted, CALL),
        judge_score=judge_score,
    )


def make_run(
    outcomes: dict[str, tuple[Category, Predicted]],
    dataset_hash="hash-dataset",
    prompt_version=1,
    prompt_hash="hash-prompt",
    model="test-model",
    judge_score: int | None = None,
) -> Run:
    """outcomes: {case_id: (expected, predicted)}. The Judge scored every case `judge_score`."""
    run_id = uuid.uuid4()
    return Run(
        id=run_id,
        timestamp=datetime.now(UTC),
        model=model,
        prompt_version=prompt_version,
        prompt_hash=prompt_hash,
        dataset_hash=dataset_hash,
        result_cases=[make_case(run_id, cid, exp, pred, judge_score=judge_score) for cid, (exp, pred) in outcomes.items()],
    )


def make_record(
    outcomes: dict[str, tuple[Category, Predicted]],
    suite_version: str = "suite-version",
    fingerprint: str = "variant-fingerprint",
    model: str = "test-model",
    source_commit: str | None = None,
    calls: Sequence[CallStats] | None = None,
    price: Price | None = None,
    judge_scores: Sequence[int | None] | None = None,
) -> RunRecord:
    """A Run as the Baseline file records it. outcomes: {case_id: (expected, predicted)}.

    `calls` are what each case's repeats measured, and `judge_scores` what
    the Judge gave each case, both in the order of `outcomes`; without them,
    the calls measured nothing and the Judge scored nothing. `price` is the
    Variant's.
    """
    measured: Sequence[CallStats | None] = calls if calls is not None else [None] * len(outcomes)
    scores: Sequence[int | None] = judge_scores if judge_scores is not None else [None] * len(outcomes)
    return RunRecord(
        run_id=uuid.uuid4(),
        created_at=datetime(2026, 1, 1, tzinfo=UTC),
        source_commit=source_commit,
        suite=SuiteRecord(name="email-triage", version=suite_version),
        variant=VariantRecord(
            prompt_file="prompts/classifier_v1.yaml",
            provider=Provider.OLLAMA,
            model=model,
            parameters=Parameters(temperature=0),
            price=price,
            fingerprint=fingerprint,
        ),
        cases=tuple(
            CaseOutcome(
                case_id=case_id,
                expected_category=expected,
                difficulty=Difficulty.EASY,
                votes=votes_of(predicted, call),
                judge_score=score,
            )
            for (case_id, (expected, predicted)), call, score in zip(outcomes.items(), measured, scores, strict=True)
        ),
    )


@pytest.fixture
def factory():
    return make_run


@pytest.fixture
def record_factory():
    return make_record
