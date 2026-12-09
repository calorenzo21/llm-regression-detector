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
import sys
from pathlib import Path

import httpx
from pydantic import ValidationError
from pydantic_settings import SettingsError

from .. import services
from ..composition import make_drift_config, make_gate
from ..config import Settings, get_settings, renamed_variables_in_use
from ..exceptions import ConfigurationError, RegressionDetectorError
from ..services import GateRequest, GateStatus, GateSummary
from . import output

DEFAULT_DATASET = "data/golden_dataset.jsonl"
EXIT_ERROR = 1
EXIT_CRITICAL = 2


def _db_path(args: argparse.Namespace, settings: Settings) -> str:
    return str(args.db or settings.db.sqlite_path)


def _gate_request(args: argparse.Namespace) -> GateRequest:
    return GateRequest(
        prompt_path=args.prompt,
        dataset_path=args.dataset,
        write_report=not args.no_report,
        alert_when_ok=args.alert,
    )


def _observer(args: argparse.Namespace) -> output.ConsoleObserver:
    return output.ConsoleObserver(model=args.model, judge=args.judge, verbose=args.verbose)


def _conclude_gate(summary: GateSummary, settings: Settings) -> int:
    output.print_gate_conclusion(summary, slack_configured=settings.slack.webhook_url is not None)
    return EXIT_CRITICAL if summary.status is GateStatus.CRITICAL else 0


def cmd_run(args: argparse.Namespace, settings: Settings, transport: httpx.AsyncBaseTransport | None) -> int:
    async def run_gate() -> GateSummary:
        async with make_gate(settings, model=args.model, judge=args.judge, transport=transport) as gate:
            return await gate.against_last_stored_run(
                _db_path(args, settings), _gate_request(args), _observer(args), save=not args.no_save
            )

    return _conclude_gate(asyncio.run(run_gate()), settings)


def cmd_compare_baseline(args: argparse.Namespace, settings: Settings, transport: httpx.AsyncBaseTransport | None) -> int:
    async def run_gate() -> GateSummary:
        async with make_gate(settings, model=args.model, judge=args.judge, transport=transport) as gate:
            return await gate.against_baseline_file(args.baseline, _gate_request(args), _observer(args))

    return _conclude_gate(asyncio.run(run_gate()), settings)


def cmd_export_baseline(args: argparse.Namespace, settings: Settings, transport: httpx.AsyncBaseTransport | None) -> int:
    written = services.write_last_run_as_baseline(_db_path(args, settings), Path(args.out))
    output.print_written_baseline(written)
    return 0 if written is not None else 1


def cmd_history(args: argparse.Namespace, settings: Settings, transport: httpx.AsyncBaseTransport | None) -> int:
    output.print_history(services.list_runs(_db_path(args, settings), limit=args.limit))
    return 0


def cmd_drift(args: argparse.Namespace, settings: Settings, transport: httpx.AsyncBaseTransport | None) -> int:
    check = services.check_drift(_db_path(args, settings), make_drift_config(settings))
    output.print_drift(check)
    return 1 if check.detected else 0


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
