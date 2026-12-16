"""Evaluate a Variant: classify every case of the Golden dataset, repeat by repeat, and let the Judge grade each summary."""

import asyncio
import uuid
from collections.abc import Callable, Collection
from dataclasses import dataclass
from datetime import UTC, datetime

from ..clients.llm import LLMClient, LLMResponse
from ..domain.classifier import get_messages
from ..domain.judge import verdict_messages
from ..domain.models import (
    CaseResult,
    Category,
    ClassifierOutput,
    Dataset,
    DatasetCase,
    JudgeVerdict,
    PromptConfig,
    Run,
    Vote,
)
from ..exceptions import InfrastructureError
from .summaries import CaseProgress


@dataclass(frozen=True)
class Evaluation:
    """A Run, and the provider failure that stopped it before every case was scored: None when the Run is complete."""

    run: Run
    stopped_by: InfrastructureError | None = None


@dataclass(frozen=True)
class _Ballot:
    """One repeat of a case: its vote, the summary that came with a valid one, and why an invalid one is invalid."""

    vote: Vote
    summary: str | None
    invalid: str | None

    @classmethod
    def of(cls, response: LLMResponse[ClassifierOutput], categories: Collection[Category], model: str) -> "_Ballot":
        # CallStats names its figures as a vote records them
        stats = response.stats.model_dump()
        if response.output is None:
            return cls(Vote(category=None, **stats), summary=None, invalid=response.invalid)
        if response.output.category not in categories:
            invalid = f"{model} answered {response.output.category}, which the Suite does not declare"
            return cls(Vote(category=None, **stats), summary=None, invalid=invalid)
        return cls(Vote(category=response.output.category, **stats), summary=response.output.summary, invalid=None)


async def classify(llm: LLMClient, email: str, prompt: PromptConfig) -> LLMResponse[ClassifierOutput]:
    return await llm.complete(get_messages(email=email, prompt=prompt), ClassifierOutput)


async def judge_summary(
    llm: LLMClient,
    email: str,
    reference_summary: str,
    predicted_summary: str,
) -> JudgeVerdict | None:
    """The Judge's verdict, or None when its answer does not parse into one: a capricious Judge leaves the case unscored."""
    response = await llm.complete(verdict_messages(email, reference_summary, predicted_summary), JudgeVerdict)
    return response.output


async def evaluate_variant(
    prompt_config: PromptConfig,
    dataset: Dataset,
    llm: LLMClient,
    *,
    categories: Collection[Category],
    repeats: int,
    concurrency: int,
    judge: LLMClient | None = None,
    on_case: Callable[[CaseProgress], None] | None = None,
) -> Evaluation:
    """Classify each case of the Golden dataset `repeats` times, each repeat a vote, and return the Run.

    A repeat whose answer doesn't parse, or names none of the Suite's
    `categories`, votes for no category, which counts against its case.

    The cases run concurrently, with at most `concurrency` calls in flight;
    a case's repeats run one after another. The Run lists the cases in the
    Golden dataset's order, whatever order they finish in.

    The Run is built entirely in memory and storing it is the caller's
    decision. The first call that fails for good, its retries spent, stops
    the Run: the cases still running are cancelled, and the Run keeps the
    cases already scored and is marked incomplete. `on_case` is called as
    each case is scored.
    """
    run_id = uuid.uuid4()
    calls = asyncio.Semaphore(concurrency)
    scored = 0

    async def evaluate_case(case: DatasetCase) -> CaseResult:
        nonlocal scored
        ballots: list[_Ballot] = []
        for _ in range(repeats):
            async with calls:
                ballots.append(_Ballot.of(await classify(llm, case.email, prompt_config), categories, llm.model))
        summaries = [(ballot.vote.category, ballot.summary) for ballot in ballots if ballot.summary is not None]
        result = CaseResult(
            case_id=case.id,
            run_id=run_id,
            expected_category=case.expected_category,
            expected_summary=case.expected_summary,
            # Empty when no repeat's vote is valid
            predicted_summary=summaries[0][1] if summaries else "",
            difficulty=case.difficulty,
            votes=tuple(ballot.vote for ballot in ballots),
        )
        # The summary of the first repeat that returned the case's prediction, so the two agree
        summary = next(
            (summary for category, summary in summaries if category == result.predicted_category),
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
            on_case(
                CaseProgress(
                    index=scored,
                    total=len(dataset.cases),
                    case_id=case.id,
                    success=result.success,
                    invalid_votes=tuple(ballot.invalid for ballot in ballots if ballot.invalid is not None),
                )
            )
        return result.model_copy(update={"predicted_summary": summary, "summary_score": summary_score})

    tasks = [asyncio.create_task(evaluate_case(case)) for case in dataset.cases]
    stopped_by = None
    try:
        await asyncio.gather(*tasks)
    except InfrastructureError as error:
        stopped_by = error
        await _cancel(tasks)
    except BaseException:
        await _cancel(tasks)
        raise

    run = Run(
        id=run_id,
        timestamp=datetime.now(UTC),
        model=llm.model,
        prompt_version=prompt_config.version,
        prompt_hash=prompt_config.hash,
        dataset_hash=dataset.hash,
        judge_model=judge.model if judge is not None else None,
        complete=stopped_by is None,
        # The cases scored before a failure stopped the Run, in the Golden dataset's order
        result_cases=[task.result() for task in tasks if not task.cancelled() and task.exception() is None],
    )
    return Evaluation(run=run, stopped_by=stopped_by)


async def _cancel(tasks: list[asyncio.Task[CaseResult]]) -> None:
    """Cancel every task still running and wait for them: no call outlives the Run, since the client closes once it
    returns."""
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
