from .metrics import accuracy, avg_summary_score
from .models import CaseDiff, Category, Run, RunDiff


def diff_runs(baseline: Run, candidate: Run) -> RunDiff | None:
    """Compare a Candidate run with its Baseline case by case: the core of the gate.

    Returns None when the Runs scored different Golden datasets: comparing
    accuracy over different cases reports Regressions that never happened.
    Equal dataset hashes also guarantee that both Runs hold the same case ids.
    """
    if baseline.dataset_hash != candidate.dataset_hash:
        return None

    baseline_by_id = {case.case_id: case for case in baseline.result_cases}

    regressions = [
        CaseDiff(baseline=baseline_by_id[case.case_id], candidate=case)
        for case in candidate.result_cases
        if baseline_by_id[case.case_id].success and not case.success
    ]

    improvements = [
        CaseDiff(baseline=baseline_by_id[case.case_id], candidate=case)
        for case in candidate.result_cases
        if not baseline_by_id[case.case_id].success and case.success
    ]

    baseline_score = avg_summary_score(baseline.result_cases)
    candidate_score = avg_summary_score(candidate.result_cases)
    summary_score_delta = candidate_score - baseline_score if baseline_score is not None and candidate_score is not None else None

    return RunDiff(
        regressions=regressions,
        improvements=improvements,
        global_delta=accuracy(candidate.result_cases) - accuracy(baseline.result_cases),
        delta_per_category={
            category: accuracy(candidate.result_cases, category) - accuracy(baseline.result_cases, category)
            for category in Category
        },
        summary_score_delta=summary_score_delta,
    )
