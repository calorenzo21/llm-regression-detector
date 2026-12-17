import uuid

from conftest import make_case
from regression_detector.domain.metrics import accuracy, judge_mean
from regression_detector.domain.models import Category, Difficulty

RID = uuid.uuid4()

CASES = [
    make_case(RID, "b1", Category.BILLING, Category.BILLING, Difficulty.EASY),
    make_case(RID, "b2", Category.BILLING, Category.ACCOUNT, Difficulty.HARD),
    make_case(RID, "t1", Category.TECHNICAL, Category.TECHNICAL, Difficulty.EASY),
    make_case(RID, "a1", Category.ACCOUNT, Category.ACCOUNT, Difficulty.HARD),
]


def test_accuracy_is_the_share_of_passing_cases():
    assert accuracy(CASES) == 0.75


def test_accuracy_can_be_taken_per_category():
    assert accuracy(CASES, category=Category.BILLING) == 0.5
    assert accuracy(CASES, category=Category.TECHNICAL) == 1.0


def test_accuracy_can_be_taken_per_difficulty():
    assert accuracy(CASES, difficulty=Difficulty.EASY) == 1.0
    assert accuracy(CASES, difficulty=Difficulty.HARD) == 0.5


def test_accuracy_of_an_empty_segment_does_not_divide_by_zero():
    assert accuracy(CASES, category=Category.GENERAL) == 0.0
    assert accuracy([]) == 0.0


def test_the_judge_mean_averages_only_the_cases_the_judge_scored():
    cases = [
        make_case(RID, "b1", Category.BILLING, Category.BILLING, judge_score=5),
        make_case(RID, "b2", Category.BILLING, Category.ACCOUNT, judge_score=2),
        # Its verdict didn't parse
        make_case(RID, "t1", Category.TECHNICAL, Category.TECHNICAL, judge_score=None),
    ]

    assert judge_mean(cases) == 3.5


def test_cases_the_judge_scored_none_of_have_no_judge_mean():
    assert judge_mean(CASES) is None
