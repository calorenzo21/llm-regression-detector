"""CLI del detector de regresiones.

Comandos:
  run               corre un eval, lo compara con el último guardado, reporta y persiste
  history           lista los runs guardados
  drift             evalúa la deriva lenta (media móvil)
  export-baseline   exporta el último run a JSON (para comparar en CI sin BD)
  compare-baseline  corre un eval y lo compara contra un baseline JSON (gate de CI)

Códigos de salida de run/compare-baseline: 0 = ok/warning, 2 = crítico (bloquea el merge).
"""

import argparse
import asyncio
import sqlite3
import sys
from contextlib import AsyncExitStack
from pathlib import Path

import httpx
from pydantic import ValidationError
from pydantic_settings import SettingsError

from . import persistence
from .alerts import build_alert_lines
from .composition import make_judge_client, make_llm_client, make_notifier
from .config import Settings, classify_status, get_settings, renamed_variables_in_use
from .diff import diff_runs
from .exceptions import ConfigurationError, NotificationError, RegressionDetectorError
from .loader import load_dataset, load_prompt
from .metrics import accuracy, detect_drift
from .models import EvalRun, RunDiff, RunStatus, RunSummary
from .report import generate_html_report, print_diff
from .runner import print_metrics, runner

DEFAULT_DATASET = "data/golden_dataset.jsonl"
EXIT_ERROR = 1
EXIT_CRITICAL = 2


def _check_prompt_consistency(conn: sqlite3.Connection, current: EvalRun) -> None:
    """Detecta el error del demo A: contenido del prompt cambiado sin subir la versión."""
    fila = conn.execute(
        "SELECT DISTINCT prompt_hash FROM runs WHERE prompt_version = ? AND prompt_hash != ?",
        (current.prompt_version, current.prompt_hash),
    ).fetchone()
    if fila:
        print(
            f"⚠️  INCONSISTENCIA: el prompt v{current.prompt_version} tiene otro contenido "
            f"que en runs anteriores ({fila[0][:12]} ≠ {current.prompt_hash[:12]}). "
            "¿Editaste el prompt sin subir la versión?"
        )


def _db_path(args: argparse.Namespace, settings: Settings) -> str:
    return str(args.db or settings.db.sqlite_path)


async def _alert(
    settings: Settings,
    transport: httpx.AsyncBaseTransport | None,
    status: RunStatus,
    diff: RunDiff,
    previous: EvalRun,
    current: EvalRun,
    report_path: str | None,
) -> None:
    async with make_notifier(settings, transport=transport) as notifier:
        try:
            await notifier.send(build_alert_lines(status, diff, previous, current, report_path))
        except NotificationError as error:
            print(f"⚠️  No se pudo enviar la alerta a Slack ({error})")
            return
    if settings.slack.webhook_url is not None:
        print("📤 Alerta enviada a Slack")


async def _evaluate(
    args: argparse.Namespace,
    settings: Settings,
    transport: httpx.AsyncBaseTransport | None,
    previous: EvalRun | None,
    save_to: sqlite3.Connection | None = None,
) -> int:
    dataset = load_dataset(args.dataset)
    prompt = load_prompt(args.prompt)

    print(
        f"Evaluando {len(dataset.cases)} casos · prompt v{prompt.version} "
        f"({prompt.hash[:12]}) · modelo {args.model or 'default'} "
        f"· judge {'ON' if args.judge else 'OFF'}\n"
    )

    async with AsyncExitStack() as clients:
        llm = await clients.enter_async_context(make_llm_client(settings, model=args.model, transport=transport))
        judge = await clients.enter_async_context(make_judge_client(settings, transport=transport)) if args.judge else None
        current = await runner(prompt, dataset, llm, judge=judge, verbose=args.verbose)
    print()
    print_metrics(current.result_cases)

    exit_code = 0
    if previous is None:
        print("ℹ️  No hay run anterior: este run queda como baseline.")  # noqa: RUF001 (output stays as is until the CLI rewrite)
    else:
        diff = diff_runs(previous, current)
        if diff is None:
            print(
                "⚠️  El dataset cambió desde el run anterior "
                f"({previous.dataset_version[:12]} → {current.dataset_version[:12]}): "
                "no se puede diffear. Este run será el nuevo baseline del dataset actual."
            )
        else:
            status = classify_status(diff, settings.thresholds)
            print_diff(diff, previous, current, status)

            trend: list[RunSummary] = []
            drift: tuple[bool, float | None] = (False, None)
            if save_to is not None:
                trend = persistence.get_run_summaries(save_to, limit=20)
                cfg = settings.drift
                accuracies = [s["accuracy"] for s in trend] + [accuracy(current.result_cases)]
                drift = detect_drift(accuracies, cfg.window, cfg.threshold)
                if drift[0]:
                    print(f"🐢 SLOW DRIFT: media móvil de {cfg.window} runs = {drift[1]:.2%} (umbral {cfg.threshold:.0%})")

            if not args.no_report:
                path = generate_html_report(previous, current, diff, status, trend, drift, dataset)
                print(f"📄 Reporte: {path}")
            else:
                path = None

            if status is not RunStatus.OK or args.alert:
                await _alert(settings, transport, status, diff, previous, current, str(path) if path else None)

            if status is RunStatus.CRITICAL:
                exit_code = EXIT_CRITICAL

    if save_to is not None and not args.no_save:
        _check_prompt_consistency(save_to, current)
        persistence.save_run(current, save_to)
        print("💾 Run guardado.")

    return exit_code


def cmd_run(args: argparse.Namespace, settings: Settings, transport: httpx.AsyncBaseTransport | None) -> int:
    conn = persistence.connect(_db_path(args, settings))
    previous = persistence.get_last_run(conn)
    return asyncio.run(_evaluate(args, settings, transport, previous, save_to=conn))


def cmd_compare_baseline(args: argparse.Namespace, settings: Settings, transport: httpx.AsyncBaseTransport | None) -> int:
    baseline = EvalRun.model_validate_json(Path(args.baseline).read_text())
    args.no_save = True
    return asyncio.run(_evaluate(args, settings, transport, baseline, save_to=None))


def cmd_export_baseline(args: argparse.Namespace, settings: Settings, transport: httpx.AsyncBaseTransport | None) -> int:
    conn = persistence.connect(_db_path(args, settings))
    run = persistence.get_last_run(conn)
    if run is None:
        print("No hay runs guardados que exportar.")
        return 1
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(run.model_dump_json(indent=2))
    print(f"Baseline exportado: {out} (run {str(run.id)[:8]}, accuracy {accuracy(run.result_cases):.2%})")
    return 0


def cmd_history(args: argparse.Namespace, settings: Settings, transport: httpx.AsyncBaseTransport | None) -> int:
    conn = persistence.connect(_db_path(args, settings))
    summaries = persistence.get_run_summaries(conn, limit=args.limit)
    if not summaries:
        print("No hay runs guardados.")
        return 0
    print(f"{'fecha':<17} {'modelo':<14} {'prompt':<8} {'accuracy':<9} {'judge':<6} {'lat. media'}")
    for s in summaries:
        judge = f"{s['avg_summary_score']:.2f}" if s["avg_summary_score"] else "—"
        lat = f"{s['avg_latency_ms']:,.0f} ms" if s["avg_latency_ms"] else "—"
        print(f"{s['timestamp'][:16]:<17} {s['model']:<14} v{s['prompt_version']:<7} {s['accuracy']:<9.2%} {judge:<6} {lat}")
    return 0


def cmd_drift(args: argparse.Namespace, settings: Settings, transport: httpx.AsyncBaseTransport | None) -> int:
    conn = persistence.connect(_db_path(args, settings))
    cfg = settings.drift
    summaries = persistence.get_run_summaries(conn, limit=cfg.window)
    detected, moving_avg = detect_drift([s["accuracy"] for s in summaries], cfg.window, cfg.threshold)
    if moving_avg is None:
        print(f"Hacen falta {cfg.window} runs para evaluar drift ({len(summaries)} disponibles).")
    elif detected:
        print(f"🐢 SLOW DRIFT: media móvil = {moving_avg:.2%} < umbral {cfg.threshold:.0%}")
        return 1
    else:
        print(f"Sin deriva: media móvil = {moving_avg:.2%} (umbral {cfg.threshold:.0%})")
    return 0


def _load_settings() -> Settings:
    """The settings, or a ConfigurationError naming each bad variable but never its value."""
    for old, new in renamed_variables_in_use().items():
        print(f"Warning: {old} is no longer read: set {new} instead.", file=sys.stderr)
    try:
        return get_settings()
    except ValidationError as error:
        lines = ["Invalid settings (environment or .env):"]
        for problem in error.errors():
            variable = "__".join(str(part) for part in problem["loc"]).upper()
            lines.append(f"  {variable}: {problem['msg']}")
        raise ConfigurationError("\n".join(lines)) from error
    except SettingsError as error:
        # A variable named after a whole group, such as DB, is read as that group in JSON
        raise ConfigurationError(
            f"Invalid settings (environment or .env): {error}. "
            "A variable named after a group (LLM, JUDGE, DB, SLACK) must hold the group as JSON."
        ) from error


def main(argv: list[str] | None = None, transport: httpx.AsyncBaseTransport | None = None) -> int:
    """Run the CLI. `transport` replaces the network under every client, for tests."""
    parser = argparse.ArgumentParser(prog="regression-detector", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    def add_eval_args(p: argparse.ArgumentParser) -> None:
        p.add_argument("--prompt", required=True, help="ruta del YAML de prompt a evaluar")
        p.add_argument("--dataset", default=DEFAULT_DATASET)
        p.add_argument("--model", default=None, help="modelo de Ollama (default: $LLM__MODEL)")
        p.add_argument("--judge", action="store_true", help="puntuar resúmenes con LLM-as-judge")
        p.add_argument("--verbose", action="store_true", help="progreso caso a caso")
        p.add_argument("--no-report", action="store_true")
        p.add_argument("--alert", action="store_true", help="notificar aunque el estado sea OK")

    p_run = sub.add_parser("run", help="eval + diff vs último run + reporte + persistencia")
    add_eval_args(p_run)
    p_run.add_argument("--no-save", action="store_true")
    p_run.add_argument("--db", default=None)
    p_run.set_defaults(fn=cmd_run)

    p_cmp = sub.add_parser("compare-baseline", help="eval + diff vs baseline JSON (gate de CI)")
    add_eval_args(p_cmp)
    p_cmp.add_argument("--baseline", required=True)
    p_cmp.set_defaults(fn=cmd_compare_baseline)

    p_exp = sub.add_parser("export-baseline", help="exporta el último run a JSON")
    p_exp.add_argument("--out", default="baselines/baseline.json")
    p_exp.add_argument("--db", default=None)
    p_exp.set_defaults(fn=cmd_export_baseline)

    p_hist = sub.add_parser("history", help="lista los runs guardados")
    p_hist.add_argument("--limit", type=int, default=20)
    p_hist.add_argument("--db", default=None)
    p_hist.set_defaults(fn=cmd_history)

    p_drift = sub.add_parser("drift", help="chequea la deriva lenta")
    p_drift.add_argument("--db", default=None)
    p_drift.set_defaults(fn=cmd_drift)

    args = parser.parse_args(argv)
    try:
        # Read before any client exists, so .env shapes every client
        settings = _load_settings()
        exit_code: int = args.fn(args, settings, transport)
    except RegressionDetectorError as error:
        print(f"Error: {error}", file=sys.stderr)
        return EXIT_ERROR
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
