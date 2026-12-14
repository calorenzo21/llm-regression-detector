import pytest

from regression_detector.domain.diff import diff_runs
from regression_detector.domain.gate import Thresholds, classify_status
from regression_detector.domain.models import Category, GateStatus

B, T, A, G = Category.BILLING, Category.TECHNICAL, Category.ACCOUNT, Category.GENERAL
THRESHOLDS = Thresholds(warning=0.03, critical=0.08, category_critical=0.25)


def _ten_passing_cases():
    return {f"c{i}": (B, B) for i in range(10)}


def test_unchanged_runs_are_ok(factory):
    outcomes = _ten_passing_cases()
    diff = diff_runs(factory(outcomes), factory(outcomes))
    assert classify_status(diff, THRESHOLDS) is GateStatus.OK


def test_an_overall_drop_is_critical(factory):
    baseline = factory(_ten_passing_cases())  # 10/10
    broken = {f"c{i}": (B, A) for i in range(2)} | {f"c{i}": (B, B) for i in range(2, 10)}
    candidate = factory(broken)  # 8/10 → -20 pts
    diff = diff_runs(baseline, candidate)
    assert classify_status(diff, THRESHOLDS) is GateStatus.CRITICAL


def test_an_overall_drop_short_of_critical_warns(factory):
    outcomes = {f"{category}{i}": (category, category) for category in (B, T, A, G) for i in range(5)}
    baseline = factory(outcomes)  # 20/20
    candidate = factory(outcomes | {"billing0": (B, T)})  # 19/20 → -5 pts, and -20 in billing, short of a collapse
    diff = diff_runs(baseline, candidate)
    assert diff.global_delta == pytest.approx(-0.05)
    assert classify_status(diff, THRESHOLDS) is GateStatus.WARNING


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
    diff = diff_runs(baseline, candidate)
    assert diff.global_delta > 0
    assert classify_status(diff, THRESHOLDS) is GateStatus.WARNING


def test_a_category_collapse_is_critical_even_when_overall_accuracy_rises(factory):
    # general goes from 2/2 to 0/2 (-100 pts in the category); the rest improves
    baseline = factory(
        {"g1": (G, G), "g2": (G, G), "a1": (A, B), "a2": (A, B), "a3": (A, B), "b1": (B, B), "b2": (B, B), "b3": (B, B)}
    )
    candidate = factory(
        {"g1": (G, A), "g2": (G, B), "a1": (A, A), "a2": (A, A), "a3": (A, A), "b1": (B, B), "b2": (B, B), "b3": (B, B)}
    )
    diff = diff_runs(baseline, candidate)
    assert diff.global_delta > 0
    assert classify_status(diff, THRESHOLDS) is GateStatus.CRITICAL
