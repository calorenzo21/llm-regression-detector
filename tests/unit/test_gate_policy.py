from regression_detector.domain.diff import diff_runs
from regression_detector.domain.gate import Thresholds, classify_status
from regression_detector.domain.models import Category, GateStatus

B, T, A, G = Category.BILLING, Category.TECHNICAL, Category.ACCOUNT, Category.GENERAL
THRESHOLDS = Thresholds(warning=0.03, critical=0.08, category_critical=0.25)


def _diez_casos_ok():
    return {f"c{i}": (B, B) for i in range(10)}


def test_ok_sin_cambios(factory):
    outcomes = _diez_casos_ok()
    diff = diff_runs(factory(outcomes), factory(outcomes))
    assert classify_status(diff, THRESHOLDS) is GateStatus.OK


def test_critical_por_caida_global(factory):
    previous = factory(_diez_casos_ok())  # 10/10
    rotos = {f"c{i}": (B, A) for i in range(2)} | {f"c{i}": (B, B) for i in range(2, 10)}
    current = factory(rotos)  # 8/10 → -20 pts
    diff = diff_runs(previous, current)
    assert classify_status(diff, THRESHOLDS) is GateStatus.CRITICAL


def test_warning_por_churn_aunque_el_neto_sea_positivo(factory):
    # 1 regresión en billing (5 casos → -20 pts, bajo el umbral de colapso de -25)
    # + 2 mejoras en technical → delta global +10 pts... pero algo que funcionaba se rompió
    previous = factory(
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
    current = factory(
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
    diff = diff_runs(previous, current)
    assert diff.global_delta > 0
    assert classify_status(diff, THRESHOLDS) is GateStatus.WARNING


def test_critical_por_colapso_de_categoria_con_global_positivo(factory):
    # general pasa de 2/2 a 0/2 (-100 pts en la categoría); el resto mejora
    previous = factory(
        {"g1": (G, G), "g2": (G, G), "a1": (A, B), "a2": (A, B), "a3": (A, B), "b1": (B, B), "b2": (B, B), "b3": (B, B)}
    )
    current = factory(
        {"g1": (G, A), "g2": (G, B), "a1": (A, A), "a2": (A, A), "a3": (A, A), "b1": (B, B), "b2": (B, B), "b3": (B, B)}
    )
    diff = diff_runs(previous, current)
    assert diff.global_delta > 0
    assert classify_status(diff, THRESHOLDS) is GateStatus.CRITICAL
