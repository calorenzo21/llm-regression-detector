"""The commands. Each one calls one use case and maps its summary to output and an exit code.

Exit codes: gate exits with a GateExit, promote with a PromoteExit, and drift
provider and drift promotion with a DriftExit; all of them exit 2 on a usage
error and 4 on any other error. drift without a command exits 1 when it finds
drift. The other
commands exit 1 on an error the project raises, and Typer exits 2 on a usage
error.
"""

import asyncio
import logging
import shlex
import sys
from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from enum import IntEnum
from pathlib import Path
from typing import Annotated

import httpx2
import typer
from pydantic import ValidationError
from pydantic_settings import SettingsError

from .. import services
from ..composition import make_drift_config, make_promotion_drift, make_provider_drift, make_run_history, make_suite_gate
from ..config import Settings, get_settings, variables_no_longer_read
from ..exceptions import ConfigurationError, RegressionDetectorError, RunHistoryNotMigratedError, UsageError
from ..services import (
    Alert,
    GateStatus,
    PromotionDriftRequest,
    ProviderDriftRequest,
    ProviderDriftSummary,
    SuiteGateRequest,
    SuiteGateSummary,
)
from .output import Output, OutputFormat, make_output

EXIT_ERROR = 1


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


class PromoteExit(IntEnum):
    """What promote's exit code tells CI. Its errors exit as gate's do."""

    # The Candidate run is the Suite's Baseline now
    PROMOTED = 0
    # The Run is incomplete, stale, of another Variant than the declared one, or critical: the Baseline file is unchanged
    REFUSED = 1
    # A bad Run file, Suite or settings
    USAGE_ERROR = GateExit.USAGE_ERROR
    # The Baseline file could not be written, or the command crashed: nothing was promoted
    INFRASTRUCTURE_ERROR = GateExit.INFRASTRUCTURE_ERROR


class DriftExit(IntEnum):
    """What drift provider's and drift promotion's exit code tells CI. Drift never blocks, so whatever they find they
    exit 0."""

    # The Suite was checked, and any alert delivered
    CHECKED = 0
    # Bad arguments, settings or Suite files, or a git history that can't be read
    USAGE_ERROR = GateExit.USAGE_ERROR
    # An external system failed, so the check found nothing or its alert wasn't delivered, or the command crashed
    INFRASTRUCTURE_ERROR = GateExit.INFRASTRUCTURE_ERROR


logger = logging.getLogger(__name__)
# What the log says before the traceback of an exception no code expected
UNEXPECTED_ERROR = "Unexpected error, so nothing was decided"
# The handler the CLI puts on the root logger, named so that a second command in one process replaces it
LOG_HANDLER = "regression-detector"


@dataclass(frozen=True)
class Runtime:
    """What a caller can swap under the CLI, handed in as Click's context object: the network under every client, and
    what their retries wait on."""

    transport: httpx2.AsyncBaseTransport | None = None
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep


app = typer.Typer(
    name="regression-detector",
    help="Gate a prompt or model change by comparing a Run of the Golden dataset with its Baseline.",
    no_args_is_help=True,
    add_completion=False,
)
db_app = typer.Typer(help="Maintain Run history's database.", no_args_is_help=True)
app.add_typer(db_app, name="db")
drift_app = typer.Typer()
app.add_typer(drift_app, name="drift")

VerboseOption = Annotated[bool, typer.Option("--verbose", help="Log diagnostics to stderr, such as each case's result.")]
DbOption = Annotated[str | None, typer.Option(help="Path of a SQLite file for Run history. (default: $DB__URL)")]
FormatOption = Annotated[
    OutputFormat, typer.Option("--format", help="text for people, or json for scripts: only JSON on stdout.")
]


@dataclass(frozen=True)
class _Invocation:
    """What a command runs with."""

    settings: Settings
    output: Output
    runtime: Runtime


@app.command()
def gate(
    ctx: typer.Context,
    suite: Annotated[str, typer.Argument(help="The Suite to gate: a directory under suites/.")],
    variant: Annotated[
        Path | None, typer.Option(help="A variant.yaml to evaluate instead of the Suite's own.", dir_okay=False)
    ] = None,
    out_dir: Annotated[Path, typer.Option(help="Where the reports go: HTML, JSON, Markdown.", file_okay=False)] = Path("reports"),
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
        ctx, output_format, verbose, exit_code_for=_exit_for_error, unexpected_exit=GateExit.INFRASTRUCTURE_ERROR
    ) as cli:
        request = SuiteGateRequest(suite=suite, variant=variant, out_dir=out_dir)
        observer = cli.output.suite_gate_observer()
        suite_gate = make_suite_gate(cli.settings, transport=cli.runtime.transport, sleep=cli.runtime.sleep)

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


def _exit_for_error(error: RegressionDetectorError) -> int:
    """For gate, promote and both drift checks: a usage error is the caller's to fix; any other error stopped the command
    before it could decide."""
    return GateExit.USAGE_ERROR if isinstance(error, UsageError) else GateExit.INFRASTRUCTURE_ERROR


@app.command()
def promote(
    ctx: typer.Context,
    suite: Annotated[str, typer.Argument(help="The Suite whose Baseline to replace: a directory under suites/.")],
    run_file: Annotated[
        Path, typer.Option("--run", help="The JSON report gate wrote for the Candidate run to promote.", dir_okay=False)
    ],
    output_format: FormatOption = OutputFormat.TEXT,
    verbose: VerboseOption = False,
) -> None:
    """Make the Candidate run in a gate's JSON report the Suite's Baseline: the only way its baseline.json changes.

    Exits 0 when the Run is promoted; 1 when it is refused for being
    incomplete, stale, of another Variant than variant.yaml's, or critical; 2
    on a usage error and 4 on any other error.
    """
    with _invocation(
        ctx, output_format, verbose, exit_code_for=_exit_for_error, unexpected_exit=PromoteExit.INFRASTRUCTURE_ERROR
    ) as cli:
        summary = services.promote(suite, run_file)
        cli.output.promotion(summary)
        raise typer.Exit(PromoteExit.PROMOTED if summary.promoted else PromoteExit.REFUSED)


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


@drift_app.callback(invoke_without_command=True)
def drift(
    ctx: typer.Context,
    db: DbOption = None,
    output_format: FormatOption = OutputFormat.TEXT,
    verbose: VerboseOption = False,
) -> None:
    """Check for drift. Without a command, check whether the moving average of the latest Runs' accuracy fell below its
    threshold, and exit 1 when it did."""
    if ctx.invoked_subcommand is not None:
        return
    with _invocation(ctx, output_format, verbose) as cli, make_run_history(cli.settings, db) as run_history:
        check = services.check_drift(run_history, make_drift_config(cli.settings))
        cli.output.drift(check)
        if check.detected:
            raise typer.Exit(EXIT_ERROR)


@drift_app.command("provider")
def drift_provider(
    ctx: typer.Context,
    suite: Annotated[str, typer.Argument(help="The Suite to check: a directory under suites/.")],
    no_history: Annotated[bool, typer.Option("--no-history", help="Leave the Run out of Run history.")] = False,
    db: DbOption = None,
    output_format: FormatOption = OutputFormat.TEXT,
    verbose: VerboseOption = False,
) -> None:
    """Run the Baseline's Variant again, gate it against the Baseline, record the Run, and alert unless it is ok.

    The Variant is the one baseline.json records, not variant.yaml's. The
    alert goes to Slack when SLACK__WEBHOOK_URL is set, and to the console
    otherwise. Drift never blocks: exits 0 whatever the Gate status, 2 on a
    usage error, and 4 on an infrastructure error or an alert Slack didn't take.
    """
    with _invocation(
        ctx, output_format, verbose, exit_code_for=_exit_for_error, unexpected_exit=DriftExit.INFRASTRUCTURE_ERROR
    ) as cli:
        request = ProviderDriftRequest(suite=suite)
        observer = cli.output.suite_gate_observer()
        provider_drift = make_provider_drift(
            cli.settings, cli.output.alert, transport=cli.runtime.transport, sleep=cli.runtime.sleep
        )

        async def check() -> ProviderDriftSummary:
            if no_history:
                return await provider_drift.run(request, None, observer)
            with make_run_history(cli.settings, db) as run_history:
                return await provider_drift.run(request, run_history, observer)

        summary = asyncio.run(check())
        cli.output.provider_drift(summary)
        raise typer.Exit(_drift_exit("Provider drift", summary.alert))


@drift_app.command("promotion")
def drift_promotion(
    ctx: typer.Context,
    suite: Annotated[str, typer.Argument(help="The Suite to check: a directory under suites/.")],
    out_dir: Annotated[Path, typer.Option(help="Where the Markdown report goes.", file_okay=False)] = Path("reports"),
    output_format: FormatOption = OutputFormat.TEXT,
    verbose: VerboseOption = False,
) -> None:
    """Read the Suite's Baselines from the git history of its baseline.json, and alert when their accuracy fell past the
    threshold across the window: Promotion drift.

    The window and the threshold are promotion_drift in suite.yaml. The
    history must be whole: in a shallow clone, fetch it first. The alert
    goes to Slack when SLACK__WEBHOOK_URL is set, and to the console
    otherwise. Drift never blocks: exits 0 whatever the trend, 2 on a usage
    error, and 4 on an alert Slack didn't take or an unexpected error.
    """
    with _invocation(
        ctx, output_format, verbose, exit_code_for=_exit_for_error, unexpected_exit=DriftExit.INFRASTRUCTURE_ERROR
    ) as cli:
        promotion_drift = make_promotion_drift(cli.settings, cli.output.alert, transport=cli.runtime.transport)
        summary = asyncio.run(promotion_drift.run(PromotionDriftRequest(suite=suite, out_dir=out_dir)))
        cli.output.promotion_drift(summary)
        raise typer.Exit(_drift_exit("Promotion drift", summary.alert))


def _drift_exit(drift: str, alert: Alert | None) -> DriftExit:
    """A check for `drift` as an exit code: whatever it found, it fails only when its alert wasn't delivered."""
    if alert is not None and alert.error is not None:
        logger.error("The %s alert was not delivered: %s.", drift, alert.error)
        return DriftExit.INFRASTRUCTURE_ERROR
    return DriftExit.CHECKED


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
    """The entry point every command goes through: logging, then settings, output and what runs under the clients.

    A project error is logged and exits with `exit_code_for` it, 1 by default.
    Any other exception is a bug: it crashes the command, or, given an
    `unexpected_exit`, logs its traceback and exits with that code, so that a
    crash never reads as a critical Gate status or a refused Promotion.
    """
    configure_logging(verbose)
    runtime = ctx.obj if isinstance(ctx.obj, Runtime) else Runtime()
    try:
        # Read before any client exists, so .env shapes every client
        yield _Invocation(_load_settings(), make_output(output_format), runtime)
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

    Libraries stay at WARNING even then: httpx2 logs each request's URL at INFO,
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
    for name, replacement in variables_no_longer_read().items():
        logger.warning("%s is no longer read: %s.", name, replacement)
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
