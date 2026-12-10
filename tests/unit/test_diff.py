from regression_detector.domain.diff import diff_runs
from regression_detector.domain.models import Category

B, T, A, G = Category.BILLING, Category.TECHNICAL, Category.ACCOUNT, Category.GENERAL


def test_regresion_y_mejora_detectadas(factory):
    previous = factory({"c1": (B, B), "c2": (T, T), "c3": (A, B)})
    current = factory({"c1": (B, A), "c2": (T, T), "c3": (A, A)})

    diff = diff_runs(previous, current)

    assert [cd.current.case_id for cd in diff.regressions_list] == ["c1"]
    assert [cd.current.case_id for cd in diff.improvements_list] == ["c3"]
    # el par conserva la predicción vieja Y la nueva (para el lado a lado)
    assert diff.regressions_list[0].prev.predicted_category == B
    assert diff.regressions_list[0].current.predicted_category == A


def test_delta_global_neto(factory):
    previous = factory({"c1": (B, B), "c2": (T, A), "c3": (A, A), "c4": (G, G)})  # 3/4
    current = factory({"c1": (B, B), "c2": (T, T), "c3": (A, A), "c4": (G, G)})  # 4/4
    diff = diff_runs(previous, current)
    assert abs(diff.global_delta - 0.25) < 1e-9


def test_delta_por_categoria(factory):
    previous = factory({"g1": (G, G), "g2": (G, G), "b1": (B, B)})
    current = factory({"g1": (G, A), "g2": (G, B), "b1": (B, B)})  # general colapsa
    diff = diff_runs(previous, current)
    assert diff.delta_per_category[G] == -1.0
    assert diff.delta_per_category[B] == 0.0


def test_datasets_distintos_no_se_comparan(factory):
    previous = factory({"c1": (B, B)}, dataset_version="hash-A")
    current = factory({"c1": (B, B)}, dataset_version="hash-B")
    assert diff_runs(previous, current) is None


def test_sin_cambios_diff_vacio(factory):
    outcomes = {"c1": (B, B), "c2": (T, A)}
    diff = diff_runs(factory(outcomes), factory(outcomes))
    assert diff.regressions_list == []
    assert diff.improvements_list == []
    assert diff.global_delta == 0.0
