import uuid

from conftest import make_case
from regression_detector.domain.metrics import accuracy, avg_summary_score, detect_drift
from regression_detector.domain.models import Category, Difficulty

RID = uuid.uuid4()

CASES = [
    make_case(RID, "b1", Category.BILLING, Category.BILLING, Difficulty.EASY),
    make_case(RID, "b2", Category.BILLING, Category.ACCOUNT, Difficulty.HARD),
    make_case(RID, "t1", Category.TECHNICAL, Category.TECHNICAL, Difficulty.EASY),
    make_case(RID, "a1", Category.ACCOUNT, Category.ACCOUNT, Difficulty.HARD, summary_score=4),
]


def test_accuracy_global():
    assert accuracy(CASES) == 0.75


def test_accuracy_por_categoria():
    assert accuracy(CASES, category=Category.BILLING) == 0.5
    assert accuracy(CASES, category=Category.TECHNICAL) == 1.0


def test_accuracy_por_dificultad():
    assert accuracy(CASES, difficulty=Difficulty.EASY) == 1.0
    assert accuracy(CASES, difficulty=Difficulty.HARD) == 0.5


def test_accuracy_estrato_vacio_no_divide_por_cero():
    assert accuracy(CASES, category=Category.GENERAL) == 0.0
    assert accuracy([]) == 0.0


def test_avg_summary_score_ignora_none():
    assert avg_summary_score(CASES) == 4.0
    assert avg_summary_score(CASES[:2]) is None


def test_drift_sin_ventana_completa():
    assert detect_drift([0.9, 0.9], window=7, threshold=0.85) == (False, None)


def test_drift_detectado():
    accs = [0.90, 0.88, 0.86, 0.84, 0.83, 0.82, 0.81]
    detected, avg = detect_drift(accs, window=7, threshold=0.85)
    assert detected
    assert avg < 0.85


def test_drift_usa_solo_la_ventana():
    accs = [0.10, 0.90, 0.90, 0.90, 0.90, 0.90, 0.90, 0.90]  # el 0.10 queda fuera
    detected, avg = detect_drift(accs, window=7, threshold=0.85)
    assert not detected
    assert avg == 0.90
