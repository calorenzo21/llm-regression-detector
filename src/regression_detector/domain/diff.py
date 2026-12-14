from collections.abc import Sequence

from .metrics import accuracy, avg_summary_score
from .models import CaseDiff, CaseOutcome, Category, CategoryDelta, Run, RunDiff


def diff_cases(baseline: Sequence[CaseOutcome], candidate: Sequence[CaseOutcome], categories: Sequence[Category]) -> RunDiff:
    """Compare a Candidate run's cases with its Baseline's, one by one: the core of the gate.

    Both Runs must hold the same case ids, as Runs of one Golden dataset do.
    `categories` are the ones to compare, in the order the diff lists them.
    """
    baseline_by_id = {case.case_id: case for case in baseline}

    regressions = [
        CaseDiff(baseline=baseline_by_id[case.case_id], candidate=case)
        for case in candidate
        if baseline_by_id[case.case_id].success and not case.success
    ]

    improvements = [
        CaseDiff(baseline=baseline_by_id[case.case_id], candidate=case)
        for case in candidate
        if not baseline_by_id[case.case_id].success and case.success
    ]

    return RunDiff(
        regressions=regressions,
        improvements=improvements,
        baseline_accuracy=accuracy(baseline),
        candidate_accuracy=accuracy(candidate),
        categories={
            category: CategoryDelta(
                cases=sum(1 for case in candidate if case.expected_category == category),
                baseline_accuracy=accuracy(baseline, category),
                candidate_accuracy=accuracy(candidate, category),
            )
            for category in categories
        },
    )


def diff_runs(baseline: Run, candidate: Run) -> RunDiff | None:
    """Compare a Candidate run with its Baseline over every category, and the Judge's mean score.

    Returns None when the Runs scored different Golden datasets: comparing
    accuracy over different cases reports Regressions that never happened.
    Equal dataset hashes also guarantee that both Runs hold the same case ids.
    """
    if baseline.dataset_hash != candidate.dataset_hash:
        return None

    baseline_score = avg_summary_score(baseline.result_cases)
    candidate_score = avg_summary_score(candidate.result_cases)
    summary_score_delta = candidate_score - baseline_score if baseline_score is not None and candidate_score is not None else None

    diff = diff_cases(baseline.result_cases, candidate.result_cases, list(Category))
    return diff.model_copy(update={"summary_score_delta": summary_score_delta})
