import uuid

from conftest import make_case
from regression_detector.domain.metrics import accuracy, avg_latency_ms, avg_summary_score, detect_drift
from regression_detector.domain.models import Category, Difficulty

RID = uuid.uuid4()

CASES = [
    make_case(RID, "b1", Category.BILLING, Category.BILLING, Difficulty.EASY),
    make_case(RID, "b2", Category.BILLING, Category.ACCOUNT, Difficulty.HARD),
    make_case(RID, "t1", Category.TECHNICAL, Category.TECHNICAL, Difficulty.EASY),
    make_case(RID, "a1", Category.ACCOUNT, Category.ACCOUNT, Difficulty.HARD, summary_score=4),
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


def test_avg_summary_score_ignores_unscored_cases():
    assert avg_summary_score(CASES) == 4.0
    assert avg_summary_score(CASES[:2]) is None


def test_avg_latency_ignores_cases_without_one():
    timed = make_case(RID, "b1", Category.BILLING, Category.BILLING).model_copy(update={"latency_ms": 300.0})
    untimed = make_case(RID, "t1", Category.TECHNICAL, Category.TECHNICAL).model_copy(update={"latency_ms": None})
    assert avg_latency_ms([timed, untimed]) == 300.0
    assert avg_latency_ms([untimed]) is None


def test_drift_needs_a_full_window():
    assert detect_drift([0.9, 0.9], window=7, threshold=0.85) == (False, None)


def test_drift_is_detected_when_the_moving_average_falls_below_the_threshold():
    accs = [0.90, 0.88, 0.86, 0.84, 0.83, 0.82, 0.81]
    detected, avg = detect_drift(accs, window=7, threshold=0.85)
    assert detected
    assert avg < 0.85


def test_drift_looks_only_at_the_window():
    accs = [0.10, 0.90, 0.90, 0.90, 0.90, 0.90, 0.90, 0.90]  # the 0.10 falls outside it
    detected, avg = detect_drift(accs, window=7, threshold=0.85)
    assert not detected
    assert avg == 0.90
