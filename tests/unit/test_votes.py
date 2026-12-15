"""A case's votes: the category each repeat returned, the majority the case predicts, and whether its repeats agree."""

import pytest
from pydantic import ValidationError

from regression_detector.domain.models import CaseOutcome, Category, Difficulty, Vote

B, T, A = Category.BILLING, Category.TECHNICAL, Category.ACCOUNT


def _case(*votes: Category | None, expected: Category = B) -> CaseOutcome:
    """A case expecting `expected`, whose repeats returned `votes` in order."""
    return CaseOutcome(
        case_id="c1",
        expected_category=expected,
        difficulty=Difficulty.EASY,
        votes=tuple(Vote(category=category) for category in votes),
    )


def test_the_category_most_repeats_returned_is_the_cases_prediction():
    case = _case(B, T, B)

    assert case.predicted_category is B
    assert case.success


def test_a_majority_for_another_category_fails_the_case():
    case = _case(T, B, T)

    assert case.predicted_category is T
    assert not case.success


@pytest.mark.parametrize("votes", [(B, T, A), (B, B, T, T)], ids=["three different", "a tie"])
def test_without_a_majority_the_case_predicts_nothing_and_fails(votes):
    case = _case(*votes)

    assert case.predicted_category is None
    assert not case.success


def test_repeats_that_disagree_make_a_flaky_case_even_when_the_majority_is_right():
    assert _case(B, T, B).flaky


def test_repeats_that_agree_make_no_flaky_case_even_when_they_are_wrong():
    case = _case(T, T, T)

    assert not case.flaky
    assert not case.success


def test_a_single_repeat_is_its_own_majority_and_never_flaky():
    case = _case(B)

    assert (case.predicted_category, case.success, case.flaky) == (B, True, False)


@pytest.mark.parametrize(
    ("votes", "predicted", "success"),
    [((B, B, None), B, True), ((B, None, None), None, False)],
    ids=["outvoted", "in the majority"],
)
def test_a_repeat_that_returned_no_category_is_a_vote_against_the_case(votes, predicted, success):
    case = _case(*votes)

    assert (case.predicted_category, case.success, case.flaky) == (predicted, success, True)


def test_a_case_needs_a_vote():
    with pytest.raises(ValidationError, match="votes"):
        _case()
