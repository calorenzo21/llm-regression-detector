"""Evaluate a Variant: classify every case of the Golden dataset, repeat by repeat, and let the Judge grade each summary."""

import asyncio
import uuid
from collections.abc import Callable
from datetime import UTC, datetime

from ..clients.llm import LLMClient, LLMResponse
from ..domain.classifier import get_messages
from ..domain.judge import verdict_messages
from ..domain.models import CaseResult, ClassifierOutput, Dataset, DatasetCase, JudgeVerdict, PromptConfig, Run, Vote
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
    *,
    repeats: int,
    concurrency: int,
    judge: LLMClient | None = None,
    on_case: Callable[[CaseProgress], None] | None = None,
) -> Run:
    """Classify each case of the Golden dataset `repeats` times, each repeat a vote, and return the Run.

    The cases run concurrently, with at most `concurrency` calls in flight;
    a case's repeats run one after another. The Run lists the cases in the
    Golden dataset's order, whatever order they finish in.

    The Run is built entirely in memory and storing it is the caller's
    decision, so a Run exists complete or not at all: the first call that
    fails cancels the others. `on_case` is called as each case is scored.
    """
    run_id = uuid.uuid4()
    calls = asyncio.Semaphore(concurrency)
    scored = 0

    async def evaluate_case(case: DatasetCase) -> CaseResult:
        nonlocal scored
        responses: list[LLMResponse[ClassifierOutput]] = []
        for _ in range(repeats):
            async with calls:
                responses.append(await classify(llm, case.email, prompt_config))
        result = CaseResult(
            case_id=case.id,
            run_id=run_id,
            expected_category=case.expected_category,
            expected_summary=case.expected_summary,
            predicted_summary=responses[0].output.summary,
            difficulty=case.difficulty,
            # CallStats names its figures as a vote records them
            votes=tuple(Vote(category=response.output.category, **response.stats.model_dump()) for response in responses),
        )
        # The summary of the first repeat that returned the case's prediction, so the two agree
        summary = next(
            (response.output.summary for response in responses if response.output.category == result.predicted_category),
            result.predicted_summary,
        )

        summary_score = None
        if judge is not None:
            async with calls:
                verdict = await judge_summary(
                    judge, email=case.email, reference_summary=case.expected_summary, predicted_summary=summary
                )
            summary_score = verdict.score if verdict else None

        scored += 1
        if on_case is not None:
            on_case(CaseProgress(index=scored, total=len(dataset.cases), case_id=case.id, success=result.success))
        return result.model_copy(update={"predicted_summary": summary, "summary_score": summary_score})

    tasks = [asyncio.create_task(evaluate_case(case)) for case in dataset.cases]
    try:
        result_cases = await asyncio.gather(*tasks)
    except BaseException:
        # No call outlives the Run: the client closes once it returns
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        raise

    return Run(
        id=run_id,
        timestamp=datetime.now(UTC),
        model=llm.model,
        prompt_version=prompt_config.version,
        prompt_hash=prompt_config.hash,
        dataset_hash=dataset.hash,
        judge_model=judge.model if judge is not None else None,
        result_cases=result_cases,
    )
