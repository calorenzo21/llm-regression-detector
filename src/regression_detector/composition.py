"""The composition root: the one place where settings become clients and use cases.

Every factory takes an optional httpx transport. In production it is None and
the clients talk to the network; the end-to-end tests pass a scripted fake.
"""

from collections.abc import AsyncIterator, Callable
from contextlib import AsyncExitStack, asynccontextmanager

import httpx

from .clients.llm import LLMClient, OllamaClient
from .clients.notifiers import ConsoleNotifier, Notifier, SlackNotifier
from .config import Settings
from .domain.metrics import DriftConfig
from .domain.suite import Provider, Thresholds, Variant
from .repositories.run_history import RunHistory
from .services import Gate, SuiteGate


def make_llm_client(
    settings: Settings,
    model: str | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> LLMClient:
    """The classifier's LLM: `model` if given, the configured model otherwise."""
    return OllamaClient(
        host=str(settings.llm.ollama_host),
        model=model or settings.llm.model,
        timeout_seconds=settings.llm.timeout_seconds,
        transport=transport,
    )


def make_variant_client(settings: Settings, variant: Variant, transport: httpx.AsyncBaseTransport | None = None) -> LLMClient:
    """The LLM a Variant declares: its provider's adapter, on its model, with its parameters."""
    match variant.provider:
        case Provider.OLLAMA:
            return OllamaClient(
                host=str(settings.llm.ollama_host),
                model=variant.model,
                timeout_seconds=settings.llm.timeout_seconds,
                transport=transport,
                temperature=variant.parameters.temperature,
            )


def make_suite_gate(settings: Settings, transport: httpx.AsyncBaseTransport | None = None) -> SuiteGate:
    """A gate for Suites, which builds each Variant's LLM client once it has read the Variant."""
    return SuiteGate(lambda variant: make_variant_client(settings, variant, transport=transport))


def make_judge_client(settings: Settings, transport: httpx.AsyncBaseTransport | None = None) -> LLMClient:
    """The Judge's LLM: on the classifier's provider, with the Judge's own model and timeout."""
    return OllamaClient(
        host=str(settings.llm.ollama_host),
        model=settings.judge.model or settings.llm.model,
        timeout_seconds=settings.judge.timeout_seconds,
        transport=transport,
    )


def make_notifier(
    settings: Settings,
    show_alert: Callable[[str], None],
    transport: httpx.AsyncBaseTransport | None = None,
) -> Notifier:
    """Slack when a webhook is configured, otherwise the console, where `show_alert` puts the alert."""
    if settings.slack.webhook_url is None:
        return ConsoleNotifier(show_alert)
    return SlackNotifier(settings.slack.webhook_url.get_secret_value(), transport=transport)


def make_run_history(settings: Settings, sqlite_path: str | None = None) -> RunHistory:
    """Run history at the configured URL, or in the SQLite file at `sqlite_path`. It closes its connections on exit."""
    return RunHistory(f"sqlite:///{sqlite_path}" if sqlite_path is not None else settings.db.url)


def make_thresholds(settings: Settings) -> Thresholds:
    """The thresholds of run and compare-baseline, which settings hold as fractions, in points."""
    return Thresholds(
        warning=_points(settings.warning_threshold),
        critical=_points(settings.critical_threshold),
        category_collapse=_points(settings.category_critical_threshold),
    )


def _points(fraction: float) -> float:
    # Rounded, because 0.03 * 100 is 3.0000000000000004
    return round(fraction * 100, 6)


def make_drift_config(settings: Settings) -> DriftConfig:
    return DriftConfig(window=settings.drift_window, threshold=settings.drift_threshold)


@asynccontextmanager
async def make_gate(
    settings: Settings,
    show_alert: Callable[[str], None],
    model: str | None = None,
    judge: bool = False,
    transport: httpx.AsyncBaseTransport | None = None,
) -> AsyncIterator[Gate]:
    """A Gate on the classifier's LLM, graded by the Judge if `judge`. Its clients close on exit.

    Without a Slack webhook, it hands its alerts to `show_alert`.
    """
    async with AsyncExitStack() as clients:
        llm = await clients.enter_async_context(make_llm_client(settings, model=model, transport=transport))
        judge_client = await clients.enter_async_context(make_judge_client(settings, transport=transport)) if judge else None
        notifier = await clients.enter_async_context(make_notifier(settings, show_alert, transport=transport))
        yield Gate(llm, judge_client, notifier, make_thresholds(settings), make_drift_config(settings))
