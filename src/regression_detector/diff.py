from .metrics import accuracy, avg_summary_score
from .models import CaseDiff, Category, EvalRun, RunDiff


def diff_runs(previous: EvalRun, current: EvalRun) -> RunDiff | None:
    """Compara dos runs caso a caso. El valor central del sistema.

    Devuelve None si los runs usaron datasets distintos: comparar accuracies
    sobre exámenes distintos produce regresiones fantasma (y de paso, hashes
    iguales garantizan los mismos case_id en ambos lados).
    """
    if previous.dataset_version != current.dataset_version:
        return None

    prev_by_id = {case.case_id: case for case in previous.result_cases}

    regressions_list = [
        CaseDiff(prev=prev_by_id[case.case_id], current=case)
        for case in current.result_cases
        if prev_by_id[case.case_id].success and not case.success
    ]

    improvements_list = [
        CaseDiff(prev=prev_by_id[case.case_id], current=case)
        for case in current.result_cases
        if not prev_by_id[case.case_id].success and case.success
    ]

    prev_score = avg_summary_score(previous.result_cases)
    curr_score = avg_summary_score(current.result_cases)
    summary_score_delta = (
        curr_score - prev_score
        if prev_score is not None and curr_score is not None
        else None
    )

    return RunDiff(
        regressions_list=regressions_list,
        improvements_list=improvements_list,
        global_delta=accuracy(current.result_cases) - accuracy(previous.result_cases),
        delta_per_category={
            cat: accuracy(current.result_cases, cat) - accuracy(previous.result_cases, cat)
            for cat in Category
        },
        summary_score_delta=summary_score_delta,
    )
