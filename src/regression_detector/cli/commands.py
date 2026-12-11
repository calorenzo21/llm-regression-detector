"""The commands. Each one calls one use case and maps its summary to output and an exit code.

Exit codes: run and compare-baseline exit 0 when the Gate status is ok or
warning, and 2 when it is critical, which blocks the merge. drift exits 1 when
it finds drift, and export-baseline when no Run is stored. Any command exits 1
on an error the project raises, and Typer exits 2 on a usage error.
"""

import asyncio
import logging
import shlex
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated

import httpx
import typer
from pydantic import ValidationError
from pydantic_settings import SettingsError

from .. import services
from ..composition import make_drift_config, make_gate, make_run_history
from ..config import Settings, get_settings, renamed_variables_in_use
from ..exceptions import ConfigurationError, RegressionDetectorError, RunHistoryNotMigratedError
from ..services import GateRequest, GateStatus, GateSummary
from .output import Output, OutputFormat, make_output

DEFAULT_DATASET = "data/golden_dataset.jsonl"
EXIT_ERROR = 1
EXIT_CRITICAL = 2

logger = logging.getLogger(__name__)
# The handler the CLI puts on the root logger, named so that a second command in one process replaces it
LOG_HANDLER = "regression-detector"


@dataclass(frozen=True)
class Runtime:
    """What a caller can swap under the CLI, handed in as Click's context object: the network under every client."""

    transport: httpx.AsyncBaseTransport | None = None


app = typer.Typer(
    name="regression-detector",
    help="Gate a prompt or model change by comparing a Run of the Golden dataset with its Baseline.",
    no_args_is_help=True,
    add_completion=False,
)
db_app = typer.Typer(help="Maintain Run history's database.", no_args_is_help=True)
app.add_typer(db_app, name="db")

PromptOption = Annotated[str, typer.Option(help="Path of the prompt YAML to evaluate.")]
DatasetOption = Annotated[str, typer.Option(help="Path of the Golden dataset (JSONL).")]
ModelOption = Annotated[str | None, typer.Option(help="Ollama model to evaluate. (default: $LLM__MODEL)")]
JudgeOption = Annotated[bool, typer.Option("--judge", help="Grade each summary with the Judge.")]
VerboseOption = Annotated[bool, typer.Option("--verbose", help="Log diagnostics to stderr, such as each case's result.")]
NoReportOption = Annotated[bool, typer.Option("--no-report", help="Skip the HTML report.")]
AlertOption = Annotated[bool, typer.Option("--alert", help="Send the alert even when the Gate status is ok.")]
DbOption = Annotated[str | None, typer.Option(help="Path of a SQLite file for Run history. (default: $DB__URL)")]
FormatOption = Annotated[
    OutputFormat, typer.Option("--format", help="text for people, or json for scripts: only JSON on stdout.")
]


@dataclass(frozen=True)
class _Invocation:
    """What a command runs with."""

    settings: Settings
    output: Output
    transport: httpx.AsyncBaseTransport | None


def _gate_request(prompt: str, dataset: str, no_report: bool, alert: bool) -> GateRequest:
    return GateRequest(prompt_path=prompt, dataset_path=dataset, write_report=not no_report, alert_when_ok=alert)


def _conclude_gate(summary: GateSummary, cli: _Invocation) -> None:
    cli.output.gate(summary, slack_configured=cli.settings.slack.webhook_url is not None)
    if summary.status is GateStatus.CRITICAL:
        raise typer.Exit(EXIT_CRITICAL)


@app.command()
def run(
    ctx: typer.Context,
    prompt: PromptOption,
    dataset: DatasetOption = DEFAULT_DATASET,
    model: ModelOption = None,
    judge: JudgeOption = False,
    verbose: VerboseOption = False,
    no_report: NoReportOption = False,
    alert: AlertOption = False,
    no_save: Annotated[bool, typer.Option("--no-save", help="Leave the Candidate run out of Run history.")] = False,
    db: DbOption = None,
    output_format: FormatOption = OutputFormat.TEXT,
) -> None:
    """Gate a Candidate run against the latest stored Run, report it and store it in Run history."""
    with _invocation(ctx, output_format, verbose) as cli:
        request = _gate_request(prompt, dataset, no_report, alert)
        observer = cli.output.gate_observer(model, judge)

        async def run_gate() -> GateSummary:
            async with make_gate(
                cli.settings, show_alert=cli.output.alert, model=model, judge=judge, transport=cli.transport
            ) as gate:
                with make_run_history(cli.settings, db) as run_history:
                    return await gate.against_last_stored_run(run_history, request, observer, save=not no_save)

        _conclude_gate(asyncio.run(run_gate()), cli)


@app.command("compare-baseline")
def compare_baseline(
    ctx: typer.Context,
    baseline: Annotated[str, typer.Option(help="Path of the Baseline file (JSON).")],
    prompt: PromptOption,
    dataset: DatasetOption = DEFAULT_DATASET,
    model: ModelOption = None,
    judge: JudgeOption = False,
    verbose: VerboseOption = False,
    no_report: NoReportOption = False,
    alert: AlertOption = False,
    output_format: FormatOption = OutputFormat.TEXT,
) -> None:
    """Gate a Candidate run against a Baseline file, as CI does."""
    with _invocation(ctx, output_format, verbose) as cli:
        request = _gate_request(prompt, dataset, no_report, alert)
        observer = cli.output.gate_observer(model, judge)

        async def run_gate() -> GateSummary:
            async with make_gate(
                cli.settings, show_alert=cli.output.alert, model=model, judge=judge, transport=cli.transport
            ) as gate:
                return await gate.against_baseline_file(baseline, request, observer)

        _conclude_gate(asyncio.run(run_gate()), cli)


@app.command("export-baseline")
def export_baseline(
    ctx: typer.Context,
    out: Annotated[str, typer.Option(help="Where to write the Baseline file.")] = "baselines/baseline.json",
    db: DbOption = None,
    output_format: FormatOption = OutputFormat.TEXT,
    verbose: VerboseOption = False,
) -> None:
    """Write the latest stored Run as a Baseline file, so CI can gate without a database."""
    with _invocation(ctx, output_format, verbose) as cli, make_run_history(cli.settings, db) as run_history:
        written = services.write_last_run_as_baseline(run_history, Path(out))
        cli.output.written_baseline(written)
        if written is None:
            raise typer.Exit(EXIT_ERROR)


@app.command()
def history(
    ctx: typer.Context,
    limit: Annotated[int, typer.Option(help="How many of the latest Runs to list.")] = 20,
    db: DbOption = None,
    output_format: FormatOption = OutputFormat.TEXT,
    verbose: VerboseOption = False,
) -> None:
    """List the stored Runs."""
    with _invocation(ctx, output_format, verbose) as cli, make_run_history(cli.settings, db) as run_history:
        runs = services.list_runs(run_history, limit=limit)
        cli.output.history(runs)


@app.command()
def drift(
    ctx: typer.Context,
    db: DbOption = None,
    output_format: FormatOption = OutputFormat.TEXT,
    verbose: VerboseOption = False,
) -> None:
    """Check whether the moving average of the latest Runs' accuracy fell below its threshold."""
    with _invocation(ctx, output_format, verbose) as cli, make_run_history(cli.settings, db) as run_history:
        check = services.check_drift(run_history, make_drift_config(cli.settings))
        cli.output.drift(check)
        if check.detected:
            raise typer.Exit(EXIT_ERROR)


@db_app.command("upgrade")
def db_upgrade(
    ctx: typer.Context,
    db: DbOption = None,
    output_format: FormatOption = OutputFormat.TEXT,
    verbose: VerboseOption = False,
) -> None:
    """Apply the migrations Run history's database is missing."""
    with _invocation(ctx, output_format, verbose) as cli, make_run_history(cli.settings, db) as run_history:
        revision = services.upgrade_run_history(run_history)
        cli.output.upgraded(revision)


@contextmanager
def _invocation(ctx: typer.Context, output_format: OutputFormat, verbose: bool) -> Iterator[_Invocation]:
    """The entry point every command goes through: logging, then settings, output and the transport under the clients.

    A project error is logged and exits 1.
    """
    configure_logging(verbose)
    runtime = ctx.obj if isinstance(ctx.obj, Runtime) else Runtime()
    try:
        # Read before any client exists, so .env shapes every client
        yield _Invocation(_load_settings(), make_output(output_format), runtime.transport)
    except RunHistoryNotMigratedError as error:
        logger.error("%s Apply the migrations with `%s`.", error, _upgrade_command(ctx))
        raise typer.Exit(EXIT_ERROR) from error
    except RegressionDetectorError as error:
        logger.error("%s", error)
        raise typer.Exit(EXIT_ERROR) from error


def configure_logging(verbose: bool) -> None:
    """Log to stderr: warnings and errors from any library, and under --verbose the project's own detail.

    Libraries stay at WARNING even then: httpx logs each request's URL at INFO,
    and a Slack webhook's URL is a secret.
    """
    handler = logging.StreamHandler(sys.stderr)
    handler.set_name(LOG_HANDLER)
    handler.setFormatter(logging.Formatter("%(levelname)s %(name)s: %(message)s" if verbose else "%(levelname)s: %(message)s"))
    root = logging.getLogger()
    for previous in [existing for existing in root.handlers if existing.get_name() == LOG_HANDLER]:
        root.removeHandler(previous)
    root.addHandler(handler)
    root.setLevel(logging.WARNING)
    logging.getLogger(__name__.partition(".")[0]).setLevel(logging.DEBUG if verbose else logging.NOTSET)


def _upgrade_command(ctx: typer.Context) -> str:
    """The command that migrates the Run history the current command points at."""
    path = ctx.params.get("db")
    return "regression-detector db upgrade" + (f" --db {shlex.quote(path)}" if path is not None else "")


def _load_settings() -> Settings:
    """The settings, or a ConfigurationError naming each bad variable but never its value."""
    for old, new in renamed_variables_in_use().items():
        logger.warning("%s is no longer read: set %s instead.", old, new)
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


def main() -> None:
    """The console script's entry point."""
    app()
