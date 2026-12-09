"""The composition root: the one place where settings become clients.

Every factory takes an optional httpx transport. In production it is None and
the clients talk to the network; the end-to-end tests pass a scripted fake.
"""

import httpx

from .clients.llm import LLMClient, OllamaClient
from .clients.notifiers import ConsoleNotifier, Notifier, SlackNotifier
from .config import Settings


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


def make_judge_client(settings: Settings, transport: httpx.AsyncBaseTransport | None = None) -> LLMClient:
    """The Judge's LLM: on the classifier's provider, with the Judge's own model and timeout."""
    return OllamaClient(
        host=str(settings.llm.ollama_host),
        model=settings.judge.model or settings.llm.model,
        timeout_seconds=settings.judge.timeout_seconds,
        transport=transport,
    )


def make_notifier(settings: Settings, transport: httpx.AsyncBaseTransport | None = None) -> Notifier:
    """Slack when a webhook is configured, the console otherwise."""
    if settings.slack.webhook_url is None:
        return ConsoleNotifier()
    return SlackNotifier(settings.slack.webhook_url.get_secret_value(), transport=transport)
