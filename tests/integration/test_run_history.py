from regression_detector.domain.models import Category
from regression_detector.repositories.run_history import (
    connect,
    get_last_run,
    get_number_runs,
    get_run_summaries,
    save_run,
)

B, T = Category.BILLING, Category.TECHNICAL


def test_round_trip_lossless(factory):
    conn = connect(":memory:")
    run = factory({"c1": (B, B), "c2": (T, B)})
    save_run(run, conn)

    recovered = get_last_run(conn)
    assert recovered == run  # Pydantic compara el árbol completo campo a campo


def test_get_last_run_devuelve_el_mas_reciente(factory):
    conn = connect(":memory:")
    save_run(factory({"c1": (B, B)}, prompt_version=1), conn)
    save_run(factory({"c1": (B, B)}, prompt_version=2), conn)
    assert get_last_run(conn).prompt_version == 2


def test_cascade_delete_no_deja_huerfanos(factory):
    conn = connect(":memory:")
    run = factory({"c1": (B, B), "c2": (T, T)})
    save_run(run, conn)

    with conn:
        conn.execute("DELETE FROM runs WHERE id = ?", (str(run.id),))

    huerfanos = conn.execute("SELECT COUNT(*) FROM case_results").fetchone()[0]
    assert huerfanos == 0
    assert get_number_runs(conn) == 0


def test_run_summaries_deriva_accuracy(factory):
    conn = connect(":memory:")
    save_run(factory({"c1": (B, B), "c2": (T, B), "c3": (T, T), "c4": (B, B)}), conn)
    resumen = get_run_summaries(conn)[0]
    assert resumen.accuracy == 0.75


def test_bd_vacia(factory):
    conn = connect(":memory:")
    assert get_last_run(conn) is None
    assert get_run_summaries(conn) == []
