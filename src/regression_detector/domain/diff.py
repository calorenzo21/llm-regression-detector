from collections.abc import Sequence

from .metrics import accuracy, category_scores, judge_mean
from .models import CaseDiff, CaseOutcome, Category, CategoryDelta, RunDiff


def diff_cases(baseline: Sequence[CaseOutcome], candidate: Sequence[CaseOutcome], categories: Sequence[Category]) -> RunDiff:
    """Compare a Candidate run's cases with its Baseline's, one by one: the core of the gate.

    Both Runs must hold the same case ids, as Runs of one Golden dataset do.
    `categories` are the ones to compare, in the order the diff lists them.
    The flipped and the Flaky cases keep the Candidate run's order.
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

    flaky = [
        CaseDiff(baseline=baseline_by_id[case.case_id], candidate=case)
        for case in candidate
        if baseline_by_id[case.case_id].flaky or case.flaky
    ]

    baseline_scores, candidate_scores = category_scores(baseline, categories), category_scores(candidate, categories)
    return RunDiff(
        cases=len(candidate),
        regressions=regressions,
        improvements=improvements,
        flaky=flaky,
        baseline_accuracy=accuracy(baseline),
        candidate_accuracy=accuracy(candidate),
        categories={
            category: CategoryDelta(
                cases=candidate_scores[category].cases,
                baseline_accuracy=baseline_scores[category].accuracy,
                candidate_accuracy=candidate_scores[category].accuracy,
            )
            for category in categories
        },
        baseline_judge_mean=judge_mean(baseline),
        candidate_judge_mean=judge_mean(candidate),
    )
