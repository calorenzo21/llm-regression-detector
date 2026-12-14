"""Diffing a Candidate run with its Baseline case by case: the core of the gate."""

import pytest

from regression_detector.domain.diff import diff_cases
from regression_detector.domain.models import Category

B, T, A, G = Category.BILLING, Category.TECHNICAL, Category.ACCOUNT, Category.GENERAL


@pytest.fixture
def diff_runs(record_factory):
    def diff(baseline: dict, candidate: dict):
        """The diff of two Runs over every category. Each maps case ids to (expected, predicted)."""
        return diff_cases(record_factory(baseline).cases, record_factory(candidate).cases, list(Category))

    return diff


def test_a_regression_and_an_improvement_are_found(diff_runs):
    baseline = {"c1": (B, B), "c2": (T, T), "c3": (A, B)}
    candidate = {"c1": (B, A), "c2": (T, T), "c3": (A, A)}

    diff = diff_runs(baseline, candidate)

    assert [case.candidate.case_id for case in diff.regressions] == ["c1"]
    assert [case.candidate.case_id for case in diff.improvements] == ["c3"]
    # A flipped case keeps both predictions, to show them side by side
    assert diff.regressions[0].baseline.predicted_category == B
    assert diff.regressions[0].candidate.predicted_category == A


def test_the_overall_delta_is_net(diff_runs):
    baseline = {"c1": (B, B), "c2": (T, A), "c3": (A, A), "c4": (G, G)}  # 3/4
    candidate = {"c1": (B, B), "c2": (T, T), "c3": (A, A), "c4": (G, G)}  # 4/4
    diff = diff_runs(baseline, candidate)
    assert abs(diff.global_delta - 0.25) < 1e-9


def test_each_category_gets_its_own_delta(diff_runs):
    baseline = {"g1": (G, G), "g2": (G, G), "b1": (B, B)}
    candidate = {"g1": (G, A), "g2": (G, B), "b1": (B, B)}  # general collapses
    diff = diff_runs(baseline, candidate)
    assert diff.delta_per_category[G] == -1.0
    assert diff.delta_per_category[B] == 0.0


def test_unchanged_runs_have_an_empty_diff(diff_runs):
    outcomes = {"c1": (B, B), "c2": (T, A)}
    diff = diff_runs(outcomes, outcomes)
    assert diff.regressions == []
    assert diff.improvements == []
    assert diff.global_delta == 0.0


def test_each_category_counts_its_cases_and_keeps_both_accuracies(diff_runs):
    baseline = {"g1": (G, G), "g2": (G, G), "b1": (B, B), "b2": (B, A), "b3": (B, B)}
    candidate = {"g1": (G, A), "g2": (G, G), "b1": (B, B), "b2": (B, B), "b3": (B, B)}

    categories = diff_runs(baseline, candidate).categories
    general, billing = categories[G], categories[B]

    assert (general.cases, general.baseline_accuracy, general.candidate_accuracy, general.delta) == (2, 1.0, 0.5, -0.5)
    assert billing.cases == 3
    assert abs(billing.delta - 1 / 3) < 1e-9
