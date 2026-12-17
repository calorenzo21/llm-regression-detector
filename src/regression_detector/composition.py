"""The composition root: the one place where settings become clients and use cases.

Every factory takes an optional httpx2 transport. In production it is None and
the clients talk to the network; the end-to-end tests pass a scripted fake. The
LLM factories also take what retries wait on: asyncio.sleep in production, and
a clock that records each wait in the end-to-end tests.
"""

import asyncio
from collections.abc import Callable

import httpx2

from .clients.llm import AnthropicClient, LLMClient, OllamaClient, RetryPolicy, Sleep
from .clients.notifiers import ConsoleNotifier, Notifier, SlackNotifier
from .config import Settings
from .domain.metrics import DriftConfig
from .domain.suite import JudgeScorer, Provider, Variant
from .exceptions import ConfigurationError
from .repositories.run_history import RunHistory
from .services import PromotionDrift, ProviderDrift, SuiteGate


def make_retry_policy(settings: Settings, sleep: Sleep = asyncio.sleep) -> RetryPolicy:
    """How every LLM call, the Judge's too, retries a failure that may pass."""
    return RetryPolicy(
        max_retries=settings.llm.max_retries,
        base_delay_seconds=settings.llm.retry_base_delay_seconds,
        max_delay_seconds=settings.llm.retry_max_delay_seconds,
        sleep=sleep,
    )


def make_variant_client(
    settings: Settings,
    variant: Variant,
    transport: httpx2.AsyncBaseTransport | None = None,
    sleep: Sleep = asyncio.sleep,
) -> LLMClient:
    """The LLM a Variant declares: its provider's adapter, on its model, with its parameters."""
    return _make_llm_client(
        settings,
        "The Variant",
        variant.provider,
        variant.model,
        timeout_seconds=settings.llm.timeout_seconds,
        temperature=variant.parameters.temperature,
        transport=transport,
        sleep=sleep,
    )


def make_judge_client(
    settings: Settings,
    judge: JudgeScorer,
    transport: httpx2.AsyncBaseTransport | None = None,
    sleep: Sleep = asyncio.sleep,
) -> LLMClient:
    """The LLM a Suite's Judge declares: its provider's adapter, on its model, with the Judge's own timeout and the same
    retries."""
    return _make_llm_client(
        settings,
        "The Judge",
        judge.provider,
        judge.model,
        timeout_seconds=settings.judge.timeout_seconds,
        temperature=None,
        transport=transport,
        sleep=sleep,
    )


def _make_llm_client(
    settings: Settings,
    caller: str,
    provider: Provider,
    model: str,
    *,
    timeout_seconds: float,
    temperature: float | None,
    transport: httpx2.AsyncBaseTransport | None,
    sleep: Sleep,
) -> LLMClient:
    """The adapter of `provider` on `model`. `caller` names who runs on it, for a missing API key."""
    match provider:
        case Provider.ANTHROPIC:
            if settings.llm.anthropic_api_key is None:
                raise ConfigurationError(f"{caller} runs on {provider}, which needs an API key: set LLM__ANTHROPIC_API_KEY.")
            return AnthropicClient(
                api_key=settings.llm.anthropic_api_key.get_secret_value(),
                model=model,
                timeout_seconds=timeout_seconds,
                transport=transport,
                retry=make_retry_policy(settings, sleep),
            )
        case Provider.OLLAMA:
            return OllamaClient(
                host=str(settings.llm.ollama_host),
                model=model,
                timeout_seconds=timeout_seconds,
                transport=transport,
                temperature=temperature,
                retry=make_retry_policy(settings, sleep),
            )


def make_suite_gate(
    settings: Settings, transport: httpx2.AsyncBaseTransport | None = None, sleep: Sleep = asyncio.sleep
) -> SuiteGate:
    """A gate for Suites, which builds each Variant's LLM client once it has read the Variant, and its Suite's Judge's."""
    return SuiteGate(
        lambda variant: make_variant_client(settings, variant, transport=transport, sleep=sleep),
        concurrency=settings.llm.concurrency,
        judge_for=lambda judge: make_judge_client(settings, judge, transport=transport, sleep=sleep),
        judge_concurrency=settings.judge.concurrency,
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


def make_provider_drift(
    settings: Settings,
    show_alert: Callable[[str], None],
    transport: httpx2.AsyncBaseTransport | None = None,
    sleep: Sleep = asyncio.sleep,
) -> ProviderDrift:
    """A check for Provider drift: the Suite gate, and the notifier its alerts go through."""
    return ProviderDrift(
        make_suite_gate(settings, transport=transport, sleep=sleep),
        notifier_for=lambda: make_notifier(settings, show_alert, transport=transport),
    )


def make_promotion_drift(
    settings: Settings,
    show_alert: Callable[[str], None],
    transport: httpx2.AsyncBaseTransport | None = None,
) -> PromotionDrift:
    """A check for Promotion drift, and the notifier its alerts go through."""
    return PromotionDrift(notifier_for=lambda: make_notifier(settings, show_alert, transport=transport))


def make_run_history(settings: Settings, sqlite_path: str | None = None) -> RunHistory:
    """Run history at the configured URL, or in the SQLite file at `sqlite_path`. It closes its connections on exit."""
    return RunHistory(f"sqlite:///{sqlite_path}" if sqlite_path is not None else settings.db.url)


def make_drift_config(settings: Settings) -> DriftConfig:
    return DriftConfig(window=settings.drift_window, threshold=settings.drift_threshold)
