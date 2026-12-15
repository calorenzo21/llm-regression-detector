from regression_detector.domain.diff import diff_cases
from regression_detector.domain.gate import Signal, TriggeredSignal, decide
from regression_detector.domain.models import Category, GateStatus
from regression_detector.domain.suite import Thresholds

B, T, A, G = Category.BILLING, Category.TECHNICAL, Category.ACCOUNT, Category.GENERAL
THRESHOLDS = Thresholds(warning=3, critical=8, category_collapse=25)


def _diff(baseline, candidate):
    """The diff of two Runs over every category."""
    return diff_cases(baseline.result_cases, candidate.result_cases, list(Category))


def _ten_passing_cases():
    return {f"c{i}": (B, B) for i in range(10)}


def _regressions(count: int) -> TriggeredSignal:
    return TriggeredSignal(signal=Signal.REGRESSIONS, status=GateStatus.WARNING, value=count, threshold=None)


def test_unchanged_runs_are_ok_with_no_signal(factory):
    outcomes = _ten_passing_cases()
    decision = decide(_diff(factory(outcomes), factory(outcomes)), THRESHOLDS)

    assert decision.status is GateStatus.OK
    assert decision.signals == ()


def test_an_overall_drop_is_critical(factory):
    baseline = factory(_ten_passing_cases())  # 10/10
    broken = {f"c{i}": (B, A) for i in range(2)} | {f"c{i}": (B, B) for i in range(2, 10)}
    candidate = factory(broken)  # 8/10 → -20 pts

    decision = decide(_diff(baseline, candidate), THRESHOLDS)

    assert decision.status is GateStatus.CRITICAL
    assert decision.signals == (
        TriggeredSignal(signal=Signal.OVERALL_DROP, status=GateStatus.CRITICAL, value=20, threshold=8),
        _regressions(2),
    )


def test_an_overall_drop_short_of_critical_warns(factory):
    outcomes = {f"{category}{i}": (category, category) for category in (B, T, A, G) for i in range(5)}
    baseline = factory(outcomes)  # 20/20
    candidate = factory(outcomes | {"billing0": (B, T)})  # 19/20 → -5 pts, and -20 in billing, short of a Category collapse

    decision = decide(_diff(baseline, candidate), THRESHOLDS)

    assert decision.status is GateStatus.WARNING
    assert decision.signals == (
        TriggeredSignal(signal=Signal.OVERALL_DROP, status=GateStatus.WARNING, value=5, threshold=3),
        _regressions(1),
    )


def test_churn_warns_even_when_the_net_delta_is_positive(factory):
    # 1 Regression in billing (5 cases → -20 pts, short of the -25 Category collapse)
    # + 2 Improvements in technical → +10 pts overall... but something that worked broke
    baseline = factory(
        {
            "b1": (B, B),
            "b2": (B, B),
            "b3": (B, B),
            "b4": (B, B),
            "b5": (B, B),
            "t1": (T, A),
            "t2": (T, A),
            "a1": (A, A),
            "a2": (A, A),
            "a3": (A, A),
        }
    )
    candidate = factory(
        {
            "b1": (B, A),
            "b2": (B, B),
            "b3": (B, B),
            "b4": (B, B),
            "b5": (B, B),
            "t1": (T, T),
            "t2": (T, T),
            "a1": (A, A),
            "a2": (A, A),
            "a3": (A, A),
        }
    )
    diff = _diff(baseline, candidate)

    decision = decide(diff, THRESHOLDS)

    assert diff.global_delta > 0
    assert decision.status is GateStatus.WARNING
    assert decision.signals == (_regressions(1),)


def test_a_category_collapse_is_critical_even_when_overall_accuracy_rises(factory):
    # general goes from 2/2 to 0/2 (-100 pts in the category); the rest improves
    baseline = factory(
        {"g1": (G, G), "g2": (G, G), "a1": (A, B), "a2": (A, B), "a3": (A, B), "b1": (B, B), "b2": (B, B), "b3": (B, B)}
    )
    candidate = factory(
        {"g1": (G, A), "g2": (G, B), "a1": (A, A), "a2": (A, A), "a3": (A, A), "b1": (B, B), "b2": (B, B), "b3": (B, B)}
    )
    diff = _diff(baseline, candidate)

    decision = decide(diff, THRESHOLDS)

    assert diff.global_delta > 0
    assert decision.status is GateStatus.CRITICAL
    assert decision.signals == (
        TriggeredSignal(signal=Signal.CATEGORY_COLLAPSE, status=GateStatus.CRITICAL, value=100, threshold=25, category=G),
        _regressions(2),
    )


def test_a_drop_of_exactly_a_threshold_leaves_it_untriggered(factory):
    # account loses 3 of its 12 cases: exactly 25 pts in the category, and 3 pts over all 100 cases
    outcomes = {f"a{i}": (A, A) for i in range(12)} | {f"b{i}": (B, B) for i in range(88)}
    candidate = factory(outcomes | {f"a{i}": (A, B) for i in range(3)})

    decision = decide(_diff(factory(outcomes), candidate), THRESHOLDS)

    assert decision.status is GateStatus.WARNING
    assert decision.signals == (_regressions(3),)


def test_a_drop_past_a_threshold_triggers_it(factory):
    # account loses 4 of its 12 cases: 33.33 pts in the category, and 4 pts over all 100 cases
    outcomes = {f"a{i}": (A, A) for i in range(12)} | {f"b{i}": (B, B) for i in range(88)}
    candidate = factory(outcomes | {f"a{i}": (A, B) for i in range(4)})

    decision = decide(_diff(factory(outcomes), candidate), THRESHOLDS)

    assert decision.status is GateStatus.CRITICAL
    assert decision.signals == (
        TriggeredSignal(signal=Signal.OVERALL_DROP, status=GateStatus.WARNING, value=4, threshold=3),
        TriggeredSignal(signal=Signal.CATEGORY_COLLAPSE, status=GateStatus.CRITICAL, value=33.333333, threshold=25, category=A),
        _regressions(4),
    )


def test_thresholds_decide_how_far_a_drop_goes(factory):
    baseline = factory(_ten_passing_cases())
    candidate = factory({f"c{i}": (B, A) for i in range(2)} | {f"c{i}": (B, B) for i in range(2, 10)})  # -20 pts
    lenient = Thresholds(warning=10, critical=30, category_collapse=50)

    decision = decide(_diff(baseline, candidate), lenient)

    assert decision.status is GateStatus.WARNING
    assert decision.signals[0] == TriggeredSignal(signal=Signal.OVERALL_DROP, status=GateStatus.WARNING, value=20, threshold=10)


# --- Flaky cases (ADR-0003): their Regressions warn, and never block ---------


def test_a_candidate_run_critical_only_through_flaky_cases_resolves_to_warning(factory):
    # general's 2 cases and 8 in billing; g1 fails by a majority of repeats that disagree
    outcomes = {"g1": (G, G), "g2": (G, G)} | {f"b{i}": (B, B) for i in range(8)}
    candidate = factory(outcomes | {"g1": (G, (B, G, B))})

    decision = decide(_diff(factory(outcomes), candidate), THRESHOLDS)

    # 10 pts overall and 50 in general would block, but only the Flaky case took them past their thresholds
    assert decision.status is GateStatus.WARNING
    assert decision.signals == (
        TriggeredSignal(signal=Signal.OVERALL_DROP, status=GateStatus.WARNING, value=10, threshold=8, flaky=True),
        TriggeredSignal(
            signal=Signal.CATEGORY_COLLAPSE, status=GateStatus.WARNING, value=50, threshold=25, category=G, flaky=True
        ),
        _regressions(1),
    )


def test_a_case_flaky_in_the_baseline_makes_its_regression_flaky(factory):
    baseline = factory({f"c{i}": (B, B) for i in range(9)} | {"c9": (B, (B, A, B))})
    candidate = factory({f"c{i}": (B, B) for i in range(9)} | {"c9": (B, (A, A, A))})

    decision = decide(_diff(baseline, candidate), THRESHOLDS)

    assert decision.status is GateStatus.WARNING
    assert decision.signals[0] == TriggeredSignal(
        signal=Signal.OVERALL_DROP, status=GateStatus.WARNING, value=10, threshold=8, flaky=True
    )


def test_steady_regressions_past_a_threshold_still_block_beside_flaky_ones(factory):
    outcomes = _ten_passing_cases()
    # c0 fails on every repeat, c1 on a majority of repeats that disagree: 20 pts, 10 of them steady
    candidate = factory(outcomes | {"c0": (B, (A, A, A)), "c1": (B, (A, B, A))})

    decision = decide(_diff(factory(outcomes), candidate), THRESHOLDS)

    assert decision.status is GateStatus.CRITICAL
    assert decision.signals == (
        TriggeredSignal(signal=Signal.OVERALL_DROP, status=GateStatus.CRITICAL, value=20, threshold=8),
        _regressions(2),
    )


def test_a_flaky_case_that_still_passes_raises_no_signal(factory):
    outcomes = _ten_passing_cases()

    decision = decide(_diff(factory(outcomes), factory(outcomes | {"c0": (B, (B, A, B))})), THRESHOLDS)

    assert decision.status is GateStatus.OK
    assert decision.signals == ()
