"""The one fake in the tests: a scripted httpx2 transport at the HTTP edge.

It speaks Ollama's chat API, Anthropic's Messages API and the Slack webhook. A
request that no test scripted fails the test, so an end-to-end test can never
reach the network.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from itertools import chain, cycle, repeat
from typing import Any

import httpx2
import pytest

# What every scripted Ollama answer reports about the call
DURATION_NS = 250_000_000
PROMPT_TOKENS = 120
COMPLETION_TOKENS = 30

ANTHROPIC_API = "https://api.anthropic.com"
# What every scripted Anthropic answer reports about the call
INPUT_TOKENS = 140
OUTPUT_TOKENS = 45


@dataclass(frozen=True)
class _Reply:
    content: str | None = None
    error: Exception | None = None
    status: int = 200
    delay_seconds: float = 0
    # A whole body sent in place of Ollama's JSON, as a proxy in front of it might
    proxy_body: str | None = None
    # The Retry-After header of an HTTP error
    retry_after: str | None = None


class FakeOllama:
    """An Ollama server that answers only the chats a test scripted.

    A chat is told apart by the output schema it requests: the classifier asks
    for a category, the Judge for a score. An email's classification is the
    same on every repeat, unless a test scripts its answers in turn.
    """

    def __init__(self) -> None:
        self.chats: list[dict[str, Any]] = []
        # The most chats it was ever answering at once
        self.most_in_flight = 0
        self._in_flight = 0
        self._classifications: dict[str, Iterator[_Reply]] = {}
        self._verdicts: dict[str, _Reply] = {}

    def classifies(self, email: str, category: str, summary: str = "A one-line summary.", after_seconds: float = 0) -> None:
        self._classifications[email] = repeat(
            _Reply(content=json.dumps({"category": category, "summary": summary}), delay_seconds=after_seconds)
        )

    def classifies_in_turn(self, email: str, categories: Sequence[str], summaries: Sequence[str] | None = None) -> None:
        """Classify `email` as each of `categories` in turn, starting over after the last, each with its own summary:
        the one in `summaries` at its position, or one naming its category."""
        summaries = summaries or [f"Summarised as {category}." for category in categories]
        replies = [
            _Reply(content=json.dumps({"category": category, "summary": summary}))
            for category, summary in zip(categories, summaries, strict=True)
        ]
        self._classifications[email] = cycle(replies)

    def answers_classification(self, email: str, content: str) -> None:
        """Answer the classification of `email` with raw content, valid or not."""
        self._classifications[email] = repeat(_Reply(content=content))

    def fails_classification(self, email: str, error: httpx2.HTTPError) -> None:
        """Raise `error` in the transport, as a dropped connection or a timeout would."""
        self._classifications[email] = repeat(_Reply(error=error))

    def crashes_classification(self, email: str) -> None:
        """Raise an error no client expects, as a bug below the client would."""
        self._classifications[email] = repeat(_Reply(error=RuntimeError("The transport broke.")))

    def refuses_classification(self, email: str, status: int, error: str) -> None:
        """Answer with an HTTP error, as Ollama does for a model that isn't pulled."""
        self._classifications[email] = repeat(_Reply(content=error, status=status))

    def answers_classification_as_a_proxy(self, email: str, status: int, body: str) -> None:
        """Answer the classification of `email` with `body` alone, not Ollama's JSON, as a proxy in front of it might."""
        self._classifications[email] = repeat(_Reply(status=status, proxy_body=body))

    def rate_limits(self, email: str, retry_after: str, times: int = 1) -> None:
        """Answer the classification of `email` with a 429 and `retry_after` `times` times, then as it was scripted."""
        self._first(email, _Reply(content="rate limited", status=429, retry_after=retry_after), times)

    def stalls(self, email: str, seconds: float, times: int = 1) -> None:
        """Take `seconds` to answer the classification of `email` `times` times, then answer as it was scripted."""
        self._first(email, _Reply(content="{}", delay_seconds=seconds), times)

    def drops_connection(self, email: str, times: int = 1) -> None:
        """Drop the connection of the classification of `email` `times` times, then answer as it was scripted."""
        self._first(email, _Reply(error=httpx2.RemoteProtocolError("Server disconnected without sending a response.")), times)

    def fails_with(self, email: str, status: int, times: int | None = None) -> None:
        """Answer the classification of `email` with HTTP `status` `times` times, then as scripted; always without `times`."""
        reply = _Reply(content=f"scripted HTTP {status}", status=status)
        if times is None:
            self._classifications[email] = repeat(reply)
        else:
            self._first(email, reply, times)

    def calls(self, email: str) -> int:
        """How many chats classified `email`."""
        return sum(1 for chat in self.chats if chat["messages"][-1]["content"] == email and "category" in _requested(chat))

    def _first(self, email: str, reply: _Reply, times: int) -> None:
        """Send `reply` `times` times before the replies scripted for `email`."""
        self._classifications[email] = chain(repeat(reply, times), self._classifications[email])

    def judges(self, summary: str, score: int, after_seconds: float = 0) -> None:
        """Grade every Judge chat about `summary` with `score`."""
        self._verdicts[summary] = _Reply(
            content=json.dumps({"score": score, "reasoning": "Scripted verdict."}), delay_seconds=after_seconds
        )

    def answers_verdict(self, summary: str, content: str) -> None:
        self._verdicts[summary] = _Reply(content=content)

    async def handle(self, request: httpx2.Request) -> httpx2.Response:
        chat = json.loads(request.content)
        self.chats.append(chat)
        last_message = chat["messages"][-1]["content"]
        requested = _requested(chat)

        if "category" in requested:
            replies = self._classifications.get(last_message)
            reply = next(replies) if replies is not None else None
        elif "score" in requested:
            reply = next((r for summary, r in self._verdicts.items() if summary in last_message), None)
        else:
            reply = None

        if reply is None:
            pytest.fail(f"Unscripted Ollama chat for schema {sorted(requested)}: {last_message[:80]!r}")
        self._in_flight += 1
        self.most_in_flight = max(self.most_in_flight, self._in_flight)
        try:
            await asyncio.sleep(reply.delay_seconds)
        finally:
            self._in_flight -= 1
        if reply.error is not None:
            raise reply.error
        if reply.proxy_body is not None:
            return httpx2.Response(reply.status, text=reply.proxy_body)
        if reply.status != 200:
            return httpx2.Response(reply.status, json={"error": reply.content}, headers=_retry_after(reply.retry_after))
        return httpx2.Response(
            200,
            json={
                "model": chat["model"],
                "created_at": "2026-01-01T00:00:00Z",
                "message": {"role": "assistant", "content": reply.content},
                "done": True,
                "total_duration": DURATION_NS,
                "prompt_eval_count": PROMPT_TOKENS,
                "eval_count": COMPLETION_TOKENS,
            },
        )


@dataclass(frozen=True)
class _Message:
    """One scripted answer of the Messages API: a message, an API error, or an error in the transport."""

    text: str = ""
    stop_reason: str = "end_turn"
    status: int = 200
    error_type: str = ""
    error: Exception | None = None
    delay_seconds: float = 0
    # A whole body sent in place of the API's JSON, as a proxy in front of it might
    proxy_body: str | None = None
    # The Retry-After header of an API error
    retry_after: str | None = None


class FakeAnthropic:
    """Anthropic's Messages API, answering only the classifications and the Judge's verdicts a test scripted.

    A message is told apart by the output schema it requests: the classifier
    asks for a category, the Judge for a score. Like the real API, it refuses
    a request without its API key, one with a system prompt among the
    messages, and one with a sampling parameter, which Claude Haiku 5.5 doesn't
    accept. Every message starts with a thinking block, as a model with
    adaptive thinking answers.
    """

    def __init__(self, api_key: str) -> None:
        self.api_key = api_key
        self.requests: list[dict[str, Any]] = []
        # The most messages it was ever answering at once
        self.most_in_flight = 0
        self._in_flight = 0
        self._classifications: dict[str, Iterator[_Message]] = {}
        self._verdicts: dict[str, Iterator[_Message]] = {}

    def classifies(self, email: str, category: str, summary: str = "A one-line summary.", after_seconds: float = 0) -> None:
        self._classifications[email] = repeat(
            _Message(text=json.dumps({"category": category, "summary": summary}), delay_seconds=after_seconds)
        )

    def answers_classification(self, email: str, text: str, stop_reason: str = "end_turn") -> None:
        """Answer the classification of `email` with raw text, valid or not, and why the model stopped."""
        self._classifications[email] = repeat(_Message(text=text, stop_reason=stop_reason))

    def refuses_classification(self, email: str, status: int, error_type: str, message: str) -> None:
        """Answer with an API error, as the API does for a bad key, an unknown model or an overload."""
        self._classifications[email] = repeat(_Message(text=message, status=status, error_type=error_type))

    def fails_classification(self, email: str, error: httpx2.HTTPError) -> None:
        """Raise `error` in the transport, as a dropped connection or a timeout would."""
        self._classifications[email] = repeat(_Message(error=error))

    def answers_classification_as_a_proxy(self, email: str, status: int, body: str) -> None:
        """Answer the classification of `email` with `body` alone, not the API's JSON, as a proxy in front of it might."""
        self._classifications[email] = repeat(_Message(status=status, proxy_body=body))

    def rate_limits(self, email: str, retry_after: str, times: int = 1) -> None:
        """Answer the classification of `email` with a 429 and `retry_after` `times` times, then as it was scripted."""
        reply = _Message(text="Rate limited", status=429, error_type="rate_limit_error", retry_after=retry_after)
        self._first(email, reply, times)

    def stalls(self, email: str, seconds: float, times: int = 1) -> None:
        """Take `seconds` to answer the classification of `email` `times` times, then answer as it was scripted."""
        self._first(email, _Message(text="{}", delay_seconds=seconds), times)

    def drops_connection(self, email: str, times: int = 1) -> None:
        """Drop the connection of the classification of `email` `times` times, then answer as it was scripted."""
        self._first(email, _Message(error=httpx2.RemoteProtocolError("Server disconnected without sending a response.")), times)

    def fails_with(self, email: str, status: int, times: int | None = None) -> None:
        """Answer the classification of `email` with HTTP `status` `times` times, then as scripted; always without `times`."""
        reply = _Message(text=f"scripted HTTP {status}", status=status, error_type=_ERROR_TYPES.get(status, "api_error"))
        if times is None:
            self._classifications[email] = repeat(reply)
        else:
            self._first(email, reply, times)

    def calls(self, email: str) -> int:
        """How many messages classified `email`."""
        return sum(1 for request in self.requests if request["messages"][-1]["content"] == email)

    def _first(self, email: str, reply: _Message, times: int) -> None:
        """Send `reply` `times` times before the replies scripted for `email`."""
        self._classifications[email] = chain(repeat(reply, times), self._classifications[email])

    def judges(self, summary: str, score: int, after_seconds: float = 0) -> None:
        """Grade every Judge message about `summary` with `score`."""
        verdict = json.dumps({"score": score, "reasoning": "Scripted verdict."})
        self._verdicts[summary] = repeat(_Message(text=verdict, delay_seconds=after_seconds))

    def answers_verdict(self, summary: str, text: str) -> None:
        """Answer every Judge message about `summary` with raw text, valid or not."""
        self._verdicts[summary] = repeat(_Message(text=text))

    def fails_verdict(self, summary: str, status: int) -> None:
        """Answer every Judge message about `summary` with HTTP `status`."""
        self._verdicts[summary] = repeat(
            _Message(text=f"scripted HTTP {status}", status=status, error_type=_ERROR_TYPES.get(status, "api_error"))
        )

    def stalls_verdict(self, summary: str, seconds: float, times: int = 1) -> None:
        """Take `seconds` to answer the Judge about `summary` `times` times, then answer as it was scripted."""
        self._verdicts[summary] = chain(repeat(_Message(text="{}", delay_seconds=seconds), times), self._verdicts[summary])

    @property
    def verdict_requests(self) -> list[dict[str, Any]]:
        """Every message that asked the Judge for a verdict."""
        return [request for request in self.requests if "score" in _schema_properties(request)]

    async def handle(self, request: httpx2.Request) -> httpx2.Response:
        if request.headers.get("authorization") != f"Bearer {self.api_key}":
            return _anthropic_error(401, "authentication_error", "invalid x-api-key")
        body = json.loads(request.content)
        self.requests.append(body)
        refusal = _invalid_request(body)
        if refusal is not None:
            return _anthropic_error(400, "invalid_request_error", refusal)

        requested = _schema_properties(body)
        last_message = body["messages"][-1]["content"]
        if "category" in requested:
            replies = self._classifications.get(last_message)
        elif "score" in requested:
            replies = next((verdicts for summary, verdicts in self._verdicts.items() if summary in last_message), None)
        else:
            replies = None
        reply = next(replies) if replies is not None else None
        if reply is None:
            pytest.fail(f"Unscripted Anthropic message for schema {sorted(requested)}: {last_message[:80]!r}")
        self._in_flight += 1
        self.most_in_flight = max(self.most_in_flight, self._in_flight)
        try:
            await asyncio.sleep(reply.delay_seconds)
        finally:
            self._in_flight -= 1
        if reply.error is not None:
            raise reply.error
        if reply.proxy_body is not None:
            return httpx2.Response(reply.status, text=reply.proxy_body)
        if reply.status != 200:
            return _anthropic_error(reply.status, reply.error_type, reply.text, reply.retry_after)
        return httpx2.Response(
            200,
            json={
                "id": "msg_01FakeMessage",
                "type": "message",
                "role": "assistant",
                "model": body["model"],
                "content": [
                    {"type": "thinking", "thinking": "", "signature": "fake-signature"},
                    {"type": "text", "text": reply.text},
                ],
                "stop_reason": reply.stop_reason,
                "stop_sequence": None,
                "usage": {"input_tokens": INPUT_TOKENS, "output_tokens": OUTPUT_TOKENS},
            },
        )


# The type the Messages API names an error of each status with
_ERROR_TYPES = {400: "invalid_request_error", 404: "not_found_error", 429: "rate_limit_error", 529: "overloaded_error"}


def _invalid_request(body: dict[str, Any]) -> str | None:
    """Why the real API would answer `body` with a 400, among the mistakes an adapter can make."""
    for parameter in ("temperature", "top_p", "top_k"):
        if parameter in body:
            return f"{parameter}: Extra inputs are not permitted"
    for index, message in enumerate(body["messages"]):
        if message["role"] not in ("user", "assistant"):
            return f"messages.{index}.role: Input should be 'user' or 'assistant'"
    return None


def _anthropic_error(status: int, error_type: str, message: str, retry_after: str | None = None) -> httpx2.Response:
    return httpx2.Response(
        status,
        json={"type": "error", "error": {"type": error_type, "message": message}, "request_id": "req_01FakeRequest"},
        headers=_retry_after(retry_after),
    )


def _retry_after(value: str | None) -> dict[str, str]:
    return {"retry-after": value} if value is not None else {}


def _schema_properties(body: dict[str, Any]) -> dict[str, Any]:
    """The properties of the schema a Messages API request asks its answer in."""
    properties: dict[str, Any] = body.get("output_config", {}).get("format", {}).get("schema", {}).get("properties", {})
    return properties


def _requested(chat: dict[str, Any]) -> dict[str, Any]:
    """The properties of the schema an Ollama chat asks its answer in."""
    properties: dict[str, Any] = chat.get("format", {}).get("properties", {})
    return properties


class FakeSlackWebhook:
    """A Slack incoming webhook that records what it was sent, or fails in the transport before it arrives."""

    def __init__(self, status: int, error: httpx2.HTTPError | None) -> None:
        self.status = status
        self.error = error
        self.messages: list[str] = []

    def handle(self, request: httpx2.Request) -> httpx2.Response:
        if self.error is not None:
            raise self.error
        self.messages.append(json.loads(request.content)["text"])
        return httpx2.Response(self.status, text="ok" if self.status == 200 else "invalid_payload")


class FakeHTTP(httpx2.AsyncBaseTransport):
    def __init__(self) -> None:
        self.requests: list[httpx2.Request] = []
        self.unscripted: list[httpx2.Request] = []
        self._ollama: dict[str, FakeOllama] = {}
        self._anthropic: FakeAnthropic | None = None
        self._slack: dict[str, FakeSlackWebhook] = {}

    def ollama(self, host: str) -> FakeOllama:
        """The Ollama server at `host`, such as "http://ollama.test:11434"."""
        return self._ollama.setdefault(str(httpx2.URL(host).copy_with(path="/")), FakeOllama())

    def anthropic(self, api_key: str) -> FakeAnthropic:
        """Anthropic's Messages API, which accepts only `api_key`."""
        self._anthropic = FakeAnthropic(api_key)
        return self._anthropic

    def slack_webhook(self, url: str, status: int = 200, error: httpx2.HTTPError | None = None) -> FakeSlackWebhook:
        self._slack[url] = FakeSlackWebhook(status, error)
        return self._slack[url]

    async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        origin = str(request.url.copy_with(path="/", query=None))
        if request.method == "POST" and request.url.path == "/api/chat" and origin in self._ollama:
            return await self._ollama[origin].handle(request)
        if request.method == "POST" and str(request.url) == f"{ANTHROPIC_API}/v1/messages" and self._anthropic is not None:
            return await self._anthropic.handle(request)
        if request.method == "POST" and str(request.url) in self._slack:
            return self._slack[str(request.url)].handle(request)
        self.unscripted.append(request)
        pytest.fail(f"Unscripted request: {request.method} {request.url}")
