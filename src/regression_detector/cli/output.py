"""The CLI's console output: renders the use cases' summaries as text."""

from ..services import (
    CaseProgress,
    Comparison,
    DriftCheck,
    EvaluationStart,
    GateOutcome,
    GateStatus,
    GateSummary,
    RunMetrics,
    RunSummary,
    WrittenBaseline,
)

_STATUS_TEXT = {
    GateStatus.OK: "✅ OK",
    GateStatus.WARNING: "⚠️ WARNING",
    GateStatus.CRITICAL: "🚨 CRITICAL",
}


class ConsoleObserver:
    """Prints a gate as it runs: what it evaluates, each case under --verbose, then the comparison."""

    def __init__(self, model: str | None, judge: bool, verbose: bool) -> None:
        self._model = model
        self._judge = judge
        self._verbose = verbose

    def evaluation_started(self, start: EvaluationStart) -> None:
        print(
            f"Evaluando {start.case_count} casos · prompt v{start.prompt_version} "
            f"({start.prompt_hash[:12]}) · modelo {self._model or 'default'} "
            f"· judge {'ON' if self._judge else 'OFF'}\n"
        )

    def case_evaluated(self, progress: CaseProgress) -> None:
        if self._verbose:
            marca = "✓" if progress.success else "✗"
            print(f"  [{progress.index:>2}/{progress.total}] {progress.case_id:<15} {marca}", flush=True)

    def outcome_ready(self, outcome: GateOutcome) -> None:
        print()
        _print_metrics(outcome.metrics)

        if outcome.baseline is None:
            print("ℹ️  No hay run anterior: este run queda como baseline.")  # noqa: RUF001 (output stays as is until the CLI rewrite)
            return
        if outcome.comparison is None:
            print(
                "⚠️  El dataset cambió desde el run anterior "
                f"({outcome.baseline.dataset_version[:12]} → {outcome.candidate.dataset_version[:12]}): "
                "no se puede diffear. Este run será el nuevo baseline del dataset actual."
            )
            return

        _print_diff(outcome.comparison)
        drift = outcome.drift
        if drift is not None and drift.detected:
            print(
                f"🐢 SLOW DRIFT: media móvil de {drift.window} runs = {drift.moving_average:.2%} (umbral {drift.threshold:.0%})"
            )
        if outcome.report_path is not None:
            print(f"📄 Reporte: {outcome.report_path}")


def print_gate_conclusion(summary: GateSummary, slack_configured: bool) -> None:
    """What the gate did after the comparison: the alert, the prompt check and the save."""
    if summary.alert is not None:
        if summary.alert.error is not None:
            print(f"⚠️  No se pudo enviar la alerta a Slack ({summary.alert.error})")
        elif slack_configured:
            print("📤 Alerta enviada a Slack")
    if summary.prompt_hash_conflict is not None:
        candidate = summary.outcome.candidate
        print(
            f"⚠️  INCONSISTENCIA: el prompt v{candidate.prompt_version} tiene otro contenido "
            f"que en runs anteriores ({summary.prompt_hash_conflict[:12]} ≠ {candidate.prompt_hash[:12]}). "
            "¿Editaste el prompt sin subir la versión?"
        )
    if summary.saved:
        print("💾 Run guardado.")


def print_upgraded(revision: str) -> None:
    print(f"Run history is at the latest migration, {revision}.")


def print_written_baseline(written: WrittenBaseline | None) -> None:
    if written is None:
        print("No hay runs guardados que exportar.")
        return
    print(f"Baseline exportado: {written.path} (run {str(written.run_id)[:8]}, accuracy {written.accuracy:.2%})")


def print_history(runs: list[RunSummary]) -> None:
    if not runs:
        print("No hay runs guardados.")
        return
    print(f"{'fecha':<17} {'modelo':<14} {'prompt':<8} {'accuracy':<9} {'judge':<6} {'lat. media'}")
    for run in runs:
        fecha = f"{run.timestamp:%Y-%m-%dT%H:%M}"
        judge = f"{run.avg_summary_score:.2f}" if run.avg_summary_score else "—"
        lat = f"{run.avg_latency_ms:,.0f} ms" if run.avg_latency_ms else "—"
        print(f"{fecha:<17} {run.model:<14} v{run.prompt_version:<7} {run.accuracy:<9.2%} {judge:<6} {lat}")


def print_drift(check: DriftCheck) -> None:
    if check.moving_average is None:
        print(f"Hacen falta {check.window} runs para evaluar drift ({check.runs_available} disponibles).")
    elif check.detected:
        print(f"🐢 SLOW DRIFT: media móvil = {check.moving_average:.2%} < umbral {check.threshold:.0%}")
    else:
        print(f"Sin deriva: media móvil = {check.moving_average:.2%} (umbral {check.threshold:.0%})")


def _print_metrics(metrics: RunMetrics) -> None:
    print(f"Precisión global: {metrics.accuracy:.2%}\n")

    print("Precisión por dificultad:")
    for difficulty, difficulty_accuracy in metrics.accuracy_by_difficulty.items():
        print(f"    {difficulty}: {difficulty_accuracy:.2%}")

    print("\nPrecisión por categoría:")
    for category, category_accuracy in metrics.accuracy_by_category.items():
        print(f"    {category}: {category_accuracy:.2%}")

    if metrics.avg_summary_score is not None:
        print(f"\nCalidad media del resumen (judge 1-5): {metrics.avg_summary_score:.2f}")

    if metrics.avg_latency_ms is not None:
        print(f"Latencia media por caso: {metrics.avg_latency_ms:,.0f} ms")
        print(f"Tokens totales: {metrics.input_tokens:,} entrada / {metrics.output_tokens:,} salida")
    print()


def _print_diff(comparison: Comparison) -> None:
    baseline, candidate, diff = comparison.baseline, comparison.candidate, comparison.diff

    print("=" * 62)
    print(f"  modelo:  {baseline.model}  →  {candidate.model}")
    print(
        f"  prompt:  v{baseline.prompt_version} ({baseline.prompt_hash[:12]})  →  "
        f"v{candidate.prompt_version} ({candidate.prompt_hash[:12]})"
    )
    print(f"  dataset: {candidate.dataset_version[:12]}  (idéntico)")
    print("=" * 62)

    icono = "📉" if diff.global_delta < 0 else "📈" if diff.global_delta > 0 else "➡️"
    print(
        f"\n{icono} accuracy: {comparison.baseline_accuracy:.2%} → {comparison.candidate_accuracy:.2%}   "
        f"(Δ {diff.global_delta * 100:+.2f} pts)"
    )
    if diff.summary_score_delta is not None:
        print(f"⚖️  calidad del resumen (judge): Δ {diff.summary_score_delta:+.2f} sobre 5")

    print(f"\n🔴 REGRESIONES ({len(diff.regressions_list)}):")
    for cd in diff.regressions_list:
        print(
            f"   [{cd.current.case_id}] antes: {cd.prev.predicted_category} ✓  →  "
            f"ahora: {cd.current.predicted_category} ✗   (esperado: {cd.current.expected_category})"
        )
    if not diff.regressions_list:
        print("   (ninguna)")

    print(f"\n🟢 MEJORAS ({len(diff.improvements_list)}):")
    for cd in diff.improvements_list:
        print(f"   [{cd.current.case_id}] antes: {cd.prev.predicted_category} ✗  →  ahora: {cd.current.predicted_category} ✓")
    if not diff.improvements_list:
        print("   (ninguna)")

    print("\n📊 Por categoría:")
    partes = [f"{cat} Δ{delta * 100:+.2f}" for cat, delta in diff.delta_per_category.items()]
    print("   " + " · ".join(partes))

    print(f"\nESTADO: {_STATUS_TEXT[comparison.status]}\n")
