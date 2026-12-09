"""Evaluate a Variant: classify every case of the Golden dataset, and let the Judge grade each summary."""

import uuid
from collections.abc import Callable
from datetime import UTC, datetime

from ..clients.llm import LLMClient, LLMResponse
from ..domain.classifier import get_messages
from ..domain.judge import verdict_messages
from ..domain.models import CaseResult, ClassifierOutput, Dataset, EvalRun, JudgeVerdict, PromptConfig
from ..exceptions import InvalidOutputError
from .summaries import CaseProgress


async def classify(llm: LLMClient, email: str, prompt: PromptConfig) -> LLMResponse[ClassifierOutput]:
    return await llm.complete(get_messages(email=email, prompt=prompt), ClassifierOutput)


async def judge_summary(
    llm: LLMClient,
    email: str,
    reference_summary: str,
    predicted_summary: str,
) -> JudgeVerdict | None:
    """The Judge's verdict, or None when its answer does not parse into one."""
    try:
        response = await llm.complete(verdict_messages(email, reference_summary, predicted_summary), JudgeVerdict)
    except InvalidOutputError:
        # A capricious Judge must not sink a whole Run: the case stays unscored
        return None
    return response.output


async def evaluate_variant(
    prompt_config: PromptConfig,
    dataset: Dataset,
    llm: LLMClient,
    judge: LLMClient | None = None,
    on_case: Callable[[CaseProgress], None] | None = None,
) -> EvalRun:
    """Corre el clasificador sobre el golden dataset completo y devuelve un EvalRun.

    Puro respecto al almacenamiento: construye el run entero en memoria y lo
    devuelve; persistirlo es decisión del llamador (atomicidad: un run existe
    completo o no existe). `on_case` se llama tras puntuar cada caso.
    """
    run_id = uuid.uuid4()
    result_cases: list[CaseResult] = []

    for i, c in enumerate(dataset.cases, start=1):
        classified = await classify(llm, c.email, prompt_config)
        resp, stats = classified.output, classified.stats

        summary_score = None
        if judge is not None:
            verdict = await judge_summary(
                judge,
                email=c.email,
                reference_summary=c.expected_summary,
                predicted_summary=resp.summary,
            )
            summary_score = verdict.score if verdict else None

        result_cases.append(
            CaseResult(
                case_id=c.id,
                run_id=run_id,
                expected_category=c.expected_category,
                predicted_category=resp.category,
                expected_summary=c.expected_summary,
                predicted_summary=resp.summary,
                success=(resp.category == c.expected_category),
                difficulty=c.expected_difficulty,
                latency_ms=stats.latency_ms,
                input_tokens=stats.input_tokens,
                output_tokens=stats.output_tokens,
                summary_score=summary_score,
            )
        )
        if on_case is not None:
            on_case(CaseProgress(index=i, total=len(dataset.cases), case_id=c.id, success=result_cases[-1].success))

    return EvalRun(
        id=run_id,
        timestamp=datetime.now(UTC),
        model=llm.model,
        prompt_version=prompt_config.version,
        prompt_hash=prompt_config.hash,
        dataset_version=dataset.hash,
        judge_model=judge.model if judge is not None else None,
        result_cases=result_cases,
    )
