"""Presentación de resultados: diff en consola y reporte HTML autocontenido."""

from datetime import UTC, datetime
from html import escape
from pathlib import Path

from .metrics import accuracy, avg_summary_score
from .models import CaseDiff, Category, Dataset, Difficulty, EvalRun, RunDiff, RunStatus, RunSummary

REPORTS_DIR = "reports"

_BANNER = {
    RunStatus.OK: ("✅ OK", "#1a7f37"),
    RunStatus.WARNING: ("⚠️ WARNING", "#9a6700"),
    RunStatus.CRITICAL: ("🚨 CRITICAL", "#cf222e"),
}


def print_diff(diff: RunDiff, previous: EvalRun, current: EvalRun, status: RunStatus) -> None:
    acc_prev = accuracy(previous.result_cases)
    acc_curr = accuracy(current.result_cases)

    print("=" * 62)
    print(f"  modelo:  {previous.model}  →  {current.model}")
    print(
        f"  prompt:  v{previous.prompt_version} ({previous.prompt_hash[:12]})  →  "
        f"v{current.prompt_version} ({current.prompt_hash[:12]})"
    )
    print(f"  dataset: {current.dataset_version[:12]}  (idéntico)")
    print("=" * 62)

    icono = "📉" if diff.global_delta < 0 else "📈" if diff.global_delta > 0 else "➡️"
    print(f"\n{icono} accuracy: {acc_prev:.2%} → {acc_curr:.2%}   (Δ {diff.global_delta * 100:+.2f} pts)")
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

    texto, _ = _BANNER[status]
    print(f"\nESTADO: {texto}\n")


def _case_rows(pairs: list[CaseDiff], dataset: Dataset | None, current: EvalRun) -> str:
    emails: dict[str, str] = {}
    if dataset is not None and dataset.hash == current.dataset_version:
        emails = {c.id: c.email for c in dataset.cases}
    rows = []
    for cd in pairs:
        email = escape(emails.get(cd.current.case_id, "—")[:180])
        rows.append(
            f"<tr><td><code>{escape(cd.current.case_id)}</code></td>"
            f"<td class='email'>{email}</td>"
            f"<td>{cd.current.expected_category}</td>"
            f"<td>{cd.prev.predicted_category}</td>"
            f"<td>{cd.current.predicted_category}</td>"
            f"<td class='email'>{escape(cd.prev.predicted_summary[:140])}</td>"
            f"<td class='email'>{escape(cd.current.predicted_summary[:140])}</td></tr>"
        )
    return "\n".join(rows) or "<tr><td colspan='7'>(ninguno)</td></tr>"


def _scorecard_rows(previous: EvalRun, current: EvalRun) -> str:
    rows = []

    def row(label: str, prev: float, curr: float) -> str:
        delta = curr - prev
        color = "#cf222e" if delta < 0 else "#1a7f37" if delta > 0 else "#57606a"
        return (
            f"<tr><td>{label}</td><td>{prev:.2%}</td><td>{curr:.2%}</td>"
            f"<td style='color:{color};font-weight:600'>{delta * 100:+.2f} pts</td></tr>"
        )

    rows.append(row("<b>Global</b>", accuracy(previous.result_cases), accuracy(current.result_cases)))
    for cat in Category:
        rows.append(
            row(f"categoría · {cat}", accuracy(previous.result_cases, category=cat), accuracy(current.result_cases, category=cat))
        )
    for d in Difficulty:
        rows.append(
            row(f"dificultad · {d}", accuracy(previous.result_cases, difficulty=d), accuracy(current.result_cases, difficulty=d))
        )
    return "\n".join(rows)


def _trend_bars(summaries: list[RunSummary]) -> str:
    if not summaries:
        return "<p>(sin historial suficiente)</p>"
    bars = []
    for s in summaries:
        acc = s["accuracy"] or 0
        fecha = s["timestamp"][:16].replace("T", " ")
        bars.append(
            "<div class='bar-row'>"
            f"<span class='bar-label'>{fecha} · v{s['prompt_version']} · {escape(s['model'])}</span>"
            f"<div class='bar-track'><div class='bar' style='width:{acc * 100:.1f}%'></div></div>"
            f"<span class='bar-value'>{acc:.1%}</span></div>"
        )
    return "\n".join(bars)


def generate_html_report(
    previous: EvalRun,
    current: EvalRun,
    diff: RunDiff,
    status: RunStatus,
    trend: list[RunSummary],
    drift: tuple[bool, float | None] = (False, None),
    dataset: Dataset | None = None,
    out_dir: str = REPORTS_DIR,
) -> Path:
    banner_text, banner_color = _BANNER[status]
    generated = datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")
    drift_detected, moving_avg = drift
    drift_html = (
        f"<p class='drift-bad'>⚠️ Slow drift: la media móvil ({moving_avg:.2%}) cayó bajo el umbral.</p>"
        if drift_detected
        else (
            f"<p>Media móvil: {moving_avg:.2%} — sin deriva.</p>"
            if moving_avg is not None
            else "<p>(aún no hay ventana completa para evaluar drift)</p>"
        )
    )
    judge_html = ""
    prev_score = avg_summary_score(previous.result_cases)
    curr_score = avg_summary_score(current.result_cases)
    if prev_score is not None and curr_score is not None:
        judge_html = (
            f"<p><b>Calidad del resumen (judge 1-5):</b> "
            f"{prev_score:.2f} → {curr_score:.2f} "
            f"(Δ {curr_score - prev_score:+.2f})</p>"
        )

    html = f"""<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="utf-8">
<title>Eval diff — {current.timestamp.strftime("%Y-%m-%d %H:%M")}</title>
<style>
  body {{ font-family: -apple-system, 'Segoe UI', sans-serif; margin: 2rem auto; max-width: 1080px;
         color: #1f2328; padding: 0 1rem; }}
  .banner {{ background: {banner_color}; color: #fff; padding: .8rem 1.2rem; border-radius: 8px;
             font-size: 1.25rem; font-weight: 700; }}
  table {{ border-collapse: collapse; width: 100%; margin: 1rem 0; font-size: .9rem; }}
  th, td {{ border: 1px solid #d0d7de; padding: .45rem .6rem; text-align: left; vertical-align: top; }}
  th {{ background: #f6f8fa; }}
  code {{ background: #f6f8fa; padding: .1rem .3rem; border-radius: 4px; }}
  .meta td:first-child {{ font-weight: 600; width: 180px; }}
  .email {{ color: #57606a; font-size: .82rem; }}
  .bar-row {{ display: flex; align-items: center; gap: .6rem; margin: .25rem 0; }}
  .bar-label {{ width: 300px; font-size: .8rem; color: #57606a; }}
  .bar-track {{ flex: 1; background: #eaeef2; border-radius: 4px; height: 14px; }}
  .bar {{ background: #0969da; height: 100%; border-radius: 4px; }}
  .bar-value {{ width: 55px; font-size: .82rem; font-weight: 600; }}
  .drift-bad {{ color: #9a6700; font-weight: 600; }}
  h2 {{ border-bottom: 1px solid #d0d7de; padding-bottom: .3rem; margin-top: 2rem; }}
</style>
</head>
<body>
<div class="banner">{banner_text} — Δ global {diff.global_delta * 100:+.2f} pts</div>

<h2>Qué cambió</h2>
<table class="meta">
  <tr><td>Modelo</td><td>{escape(previous.model)} → {escape(current.model)}</td></tr>
  <tr><td>Prompt</td><td>v{previous.prompt_version} (<code>{previous.prompt_hash[:12]}</code>) →
      v{current.prompt_version} (<code>{current.prompt_hash[:12]}</code>)</td></tr>
  <tr><td>Dataset</td><td><code>{current.dataset_version[:12]}</code> (idéntico en ambos runs)</td></tr>
  <tr><td>Runs</td><td>{previous.timestamp:%Y-%m-%d %H:%M} → {current.timestamp:%Y-%m-%d %H:%M} UTC</td></tr>
</table>
{judge_html}

<h2>Scorecard</h2>
<table>
  <tr><th>Segmento</th><th>Anterior</th><th>Actual</th><th>Δ</th></tr>
  {_scorecard_rows(previous, current)}
</table>

<h2>🔴 Regresiones ({len(diff.regressions_list)})</h2>
<table>
  <tr><th>Caso</th><th>Email</th><th>Esperado</th><th>Antes</th><th>Ahora</th>
      <th>Resumen antes</th><th>Resumen ahora</th></tr>
  {_case_rows(diff.regressions_list, dataset, current)}
</table>

<h2>🟢 Mejoras ({len(diff.improvements_list)})</h2>
<table>
  <tr><th>Caso</th><th>Email</th><th>Esperado</th><th>Antes</th><th>Ahora</th>
      <th>Resumen antes</th><th>Resumen ahora</th></tr>
  {_case_rows(diff.improvements_list, dataset, current)}
</table>

<h2>Tendencia (últimos {len(trend)} runs)</h2>
{_trend_bars(trend)}
{drift_html}

<p style="color:#57606a;font-size:.8rem;margin-top:2rem">Generado {generated} · regression-detector</p>
</body>
</html>"""

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"eval-report-{current.timestamp.strftime('%Y%m%d-%H%M%S')}.html"
    path.write_text(html, encoding="utf-8")
    return path
