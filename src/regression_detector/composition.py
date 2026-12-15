"""The composition root: the one place where settings become clients and use cases.

Every factory takes an optional httpx2 transport. In production it is None and
the clients talk to the network; the end-to-end tests pass a scripted fake.
"""

from collections.abc import Callable

import httpx2

from .clients.llm import AnthropicClient, LLMClient, OllamaClient
from .clients.notifiers import ConsoleNotifier, Notifier, SlackNotifier
from .config import Settings
from .domain.metrics import DriftConfig
from .domain.suite import Provider, Variant
from .exceptions import ConfigurationError
from .repositories.run_history import RunHistory
from .services import SuiteGate


def make_variant_client(settings: Settings, variant: Variant, transport: httpx2.AsyncBaseTransport | None = None) -> LLMClient:
    """The LLM a Variant declares: its provider's adapter, on its model, with its parameters."""
    match variant.provider:
        case Provider.ANTHROPIC:
            if settings.llm.anthropic_api_key is None:
                raise ConfigurationError(
                    f"The Variant runs on {variant.provider}, which needs an API key: set LLM__ANTHROPIC_API_KEY."
                )
            return AnthropicClient(
                api_key=settings.llm.anthropic_api_key.get_secret_value(),
                model=variant.model,
                timeout_seconds=settings.llm.timeout_seconds,
                transport=transport,
            )
        case Provider.OLLAMA:
            return OllamaClient(
                host=str(settings.llm.ollama_host),
                model=variant.model,
                timeout_seconds=settings.llm.timeout_seconds,
                transport=transport,
                temperature=variant.parameters.temperature,
            )


def make_suite_gate(settings: Settings, transport: httpx2.AsyncBaseTransport | None = None) -> SuiteGate:
    """A gate for Suites, which builds each Variant's LLM client once it has read the Variant."""
    return SuiteGate(
        lambda variant: make_variant_client(settings, variant, transport=transport), concurrency=settings.llm.concurrency
    )


def make_judge_client(settings: Settings, transport: httpx2.AsyncBaseTransport | None = None) -> LLMClient:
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
    transport: httpx2.AsyncBaseTransport | None = None,
) -> Notifier:
    """Slack when a webhook is configured, otherwise the console, where `show_alert` puts the alert."""
    if settings.slack.webhook_url is None:
        return ConsoleNotifier(show_alert)
    return SlackNotifier(settings.slack.webhook_url.get_secret_value(), transport=transport)


def make_run_history(settings: Settings, sqlite_path: str | None = None) -> RunHistory:
    """Run history at the configured URL, or in the SQLite file at `sqlite_path`. It closes its connections on exit."""
    return RunHistory(f"sqlite:///{sqlite_path}" if sqlite_path is not None else settings.db.url)


def make_drift_config(settings: Settings) -> DriftConfig:
    return DriftConfig(window=settings.drift_window, threshold=settings.drift_threshold)
