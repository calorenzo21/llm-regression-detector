"""The commands. Each one calls one use case and maps its summary to output and an exit code.

Exit codes: gate exits with a GateExit. run and compare-baseline, which gate
replaces, exit 0 when the Gate status is ok or warning, and 2 when it is
critical. drift exits 1 when it finds drift, and export-baseline when no Run is
stored. Every command but gate exits 1 on an error the project raises, and
Typer exits 2 on a usage error.
"""

import asyncio
import logging
import shlex
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from enum import IntEnum
from pathlib import Path
from typing import Annotated

import httpx
import typer
from pydantic import ValidationError
from pydantic_settings import SettingsError

from .. import services
from ..composition import make_drift_config, make_gate, make_run_history, make_suite_gate
from ..config import Settings, get_settings, renamed_variables_in_use
from ..exceptions import ConfigurationError, RegressionDetectorError, RunHistoryNotMigratedError, UsageError
from ..services import GateRequest, GateStatus, GateSummary, SuiteGateRequest, SuiteGateSummary
from .output import Output, OutputFormat, make_output

DEFAULT_DATASET = "suites/email-triage/golden_dataset.jsonl"
EXIT_ERROR = 1
EXIT_CRITICAL = 2


class GateExit(IntEnum):
    """What gate's exit code tells CI, which acts on it alone."""

    # The Gate status is ok or warning
    PASSED = 0
    # The Gate status is critical: the merge is blocked
    BLOCKED = 1
    # Bad arguments, settings or Suite files
    USAGE_ERROR = 2
    # No Baseline, a Baseline that isn't comparable, or a passing Run of another Variant
    PROMOTION_REQUIRED = 3
    # An external system failed, so there is no gate decision
    INFRASTRUCTURE_ERROR = 4


logger = logging.getLogger(__name__)
# What the log says before the traceback of an exception no code expected
UNEXPECTED_ERROR = "Unexpected error, so there is no gate decision"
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


@app.command()
def gate(
    ctx: typer.Context,
    suite: Annotated[str, typer.Argument(help="The Suite to gate: a directory under suites/.")],
    variant: Annotated[
        Path | None, typer.Option(help="A variant.yaml to evaluate instead of the Suite's own.", dir_okay=False)
    ] = None,
    out_dir: Annotated[Path, typer.Option(help="Where to write the HTML and JSON reports.", file_okay=False)] = Path("reports"),
    no_history: Annotated[bool, typer.Option("--no-history", help="Leave the Candidate run out of Run history.")] = False,
    db: DbOption = None,
    output_format: FormatOption = OutputFormat.TEXT,
    verbose: VerboseOption = False,
) -> None:
    """Gate the Suite's Variant against the Suite's Baseline, write the reports and record the Run.

    Exits 0 when the Gate status is ok or warning, 1 when it is critical, 2 on a
    usage error, 3 when Promotion is required and 4 on an infrastructure error.
    """
    with _invocation(
        ctx, output_format, verbose, exit_code_for=_gate_exit_for_error, unexpected_exit=GateExit.INFRASTRUCTURE_ERROR
    ) as cli:
        request = SuiteGateRequest(suite=suite, variant=variant, out_dir=out_dir)
        observer = cli.output.suite_gate_observer()
        suite_gate = make_suite_gate(cli.settings, transport=cli.transport)

        async def run_gate() -> SuiteGateSummary:
            if no_history:
                return await suite_gate.run(request, None, observer)
            with make_run_history(cli.settings, db) as run_history:
                return await suite_gate.run(request, run_history, observer)

        summary = asyncio.run(run_gate())
        cli.output.suite_gate(summary)
        raise typer.Exit(_gate_exit(summary))


def _gate_exit(summary: SuiteGateSummary) -> GateExit:
    """The gate's outcome as an exit code. Critical takes precedence over Promotion required."""
    if summary.status is GateStatus.CRITICAL:
        return GateExit.BLOCKED
    if summary.promotion_required is not None:
        return GateExit.PROMOTION_REQUIRED
    return GateExit.PASSED


def _gate_exit_for_error(error: RegressionDetectorError) -> int:
    """A usage error is the caller's to fix; any other error stopped the gate before it could decide."""
    return GateExit.USAGE_ERROR if isinstance(error, UsageError) else GateExit.INFRASTRUCTURE_ERROR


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
def _invocation(
    ctx: typer.Context,
    output_format: OutputFormat,
    verbose: bool,
    exit_code_for: Callable[[RegressionDetectorError], int] = lambda error: EXIT_ERROR,
    unexpected_exit: int | None = None,
) -> Iterator[_Invocation]:
    """The entry point every command goes through: logging, then settings, output and the transport under the clients.

    A project error is logged and exits with `exit_code_for` it, 1 by default.
    Any other exception is a bug: it crashes the command, or, given an
    `unexpected_exit`, logs its traceback and exits with that code, so that a
    gate's crash never reads as a critical Gate status.
    """
    configure_logging(verbose)
    runtime = ctx.obj if isinstance(ctx.obj, Runtime) else Runtime()
    try:
        # Read before any client exists, so .env shapes every client
        yield _Invocation(_load_settings(), make_output(output_format), runtime.transport)
    except RunHistoryNotMigratedError as error:
        logger.error("%s Apply the migrations with `%s`.", error, _upgrade_command(ctx))
        raise typer.Exit(exit_code_for(error)) from error
    except RegressionDetectorError as error:
        logger.error("%s", error)
        raise typer.Exit(exit_code_for(error)) from error
    except typer.Exit:
        raise
    except Exception as error:
        if unexpected_exit is None:
            raise
        logger.exception("%s: %s", UNEXPECTED_ERROR, error)
        raise typer.Exit(unexpected_exit) from error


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
