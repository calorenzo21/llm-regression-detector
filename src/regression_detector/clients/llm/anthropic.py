"""Anthropic's Messages API through the official SDK: the hosted provider CI gates on."""

import asyncio
from collections.abc import Sequence
from time import perf_counter

import httpx2
from anthropic import (
    APIConnectionError,
    APIStatusError,
    APITimeoutError,
    AsyncAnthropic,
    DefaultAsyncHttpxClient,
    omit,
    transform_schema,
)
from anthropic.types import Message as AnthropicMessage
from anthropic.types import MessageParam
from pydantic import BaseModel, ValidationError

from ...domain.models import CallStats, Message
from ...exceptions import LLMTransportError, UnfinishedAnswerError
from .base import LLMClient, LLMResponse
from .retry import RetryPolicy, TransientError, is_transient, retry_after

API_URL = "https://api.anthropic.com"
# Room for a short answer after the adaptive thinking that current Claude models run by
# default, since thinking counts toward it
MAX_TOKENS = 16_000


class AnthropicClient(LLMClient):
    def __init__(
        self,
        api_key: str,
        model: str,
        timeout_seconds: float,
        transport: httpx2.AsyncBaseTransport | None = None,
        *,
        retry: RetryPolicy,
    ) -> None:
        self.model = model
        self._timeout_seconds = timeout_seconds
        self._retry = retry
        # The SDK bounds each phase of a request; _create also bounds the whole call
        self._client = AsyncAnthropic(
            api_key=api_key,
            # Given here so the SDK doesn't read ANTHROPIC_BASE_URL: only the settings read the environment
            base_url=API_URL,
            timeout=timeout_seconds,
            # Off: the retry policy retries, so a call makes the same attempts whatever its provider
            max_retries=0,
            http_client=DefaultAsyncHttpxClient(transport=transport),
        )

    async def complete[T: BaseModel](self, messages: Sequence[Message], output_schema: type[T]) -> LLMResponse[T]:
        system, conversation = _split_system(messages)
        response, latency_ms = await self._retry.call(lambda: self._create(system, conversation, output_schema))

        stats = CallStats(
            latency_ms=latency_ms,
            input_tokens=response.usage.input_tokens,
            output_tokens=response.usage.output_tokens,
        )
        match response.stop_reason:
            case "end_turn":
                pass
            # The model's own behaviour, which the gate measures: no category
            case "refusal":
                return LLMResponse(output=None, stats=stats, invalid=f"{self.model} refused to answer")
            # This adapter's budget, not the Variant's quality: as a vote, it would fail the case for the adapter
            case "max_tokens":
                raise UnfinishedAnswerError(
                    f"{self.model} ran out of its {MAX_TOKENS} output tokens (MAX_TOKENS) before it finished its answer"
                )
            case _:
                raise UnfinishedAnswerError(f"{self.model} did not finish its answer: stop_reason {response.stop_reason}")
        # A thinking block may come first: the answer is the text
        text = "".join(block.text for block in response.content if block.type == "text")
        try:
            output = output_schema.model_validate_json(text)
        except ValidationError:
            invalid = f"{self.model} answered outside the {output_schema.__name__} schema: {text[:200]!r}"
            return LLMResponse(output=None, stats=stats, invalid=invalid)
        return LLMResponse(output=output, stats=stats)

    async def _create(
        self, system: str, conversation: list[MessageParam], output_schema: type[BaseModel]
    ) -> tuple[AnthropicMessage, float]:
        """One call to the Messages API, and how long it took in milliseconds. A failure that may pass is a TransientError."""
        start = perf_counter()
        try:
            async with asyncio.timeout(self._timeout_seconds):
                response = await self._client.messages.create(
                    model=self.model,
                    max_tokens=MAX_TOKENS,
                    system=system if system else omit,
                    messages=conversation,
                    # The API constrains the answer to this JSON schema, rewritten into the subset it supports
                    output_config={"format": {"type": "json_schema", "schema": transform_schema(output_schema)}},
                )
        except (TimeoutError, APITimeoutError) as exc:
            raise TransientError(f"Anthropic did not answer within {self._timeout_seconds:g}s") from exc
        except APIStatusError as exc:
            message = f"Anthropic answered HTTP {exc.status_code}{_error_detail(exc)}"
            if is_transient(exc.status_code):
                raise TransientError(message, retry_after(exc.response.headers)) from exc
            raise LLMTransportError(message) from exc
        except APIConnectionError as exc:
            cause = exc.__cause__ or exc
            raise TransientError(f"Could not reach Anthropic at {API_URL}: {type(cause).__name__} {cause}".strip()) from exc
        # The SDK hands back a body that isn't JSON as it came, such as a proxy's sign-in page
        if not isinstance(response, AnthropicMessage):
            raise LLMTransportError("Anthropic sent something other than a Messages API response")
        return response, (perf_counter() - start) * 1000

    async def aclose(self) -> None:
        await self._client.close()


def _split_system(messages: Sequence[Message]) -> tuple[str, list[MessageParam]]:
    """The system prompt, which the Messages API takes apart, and the conversation of user and assistant turns."""
    system = "\n\n".join(message["content"] for message in messages if message["role"] == "system")
    conversation: list[MessageParam] = []
    for message in messages:
        if message["role"] == "user":
            conversation.append({"role": "user", "content": message["content"]})
        elif message["role"] == "assistant":
            conversation.append({"role": "assistant", "content": message["content"]})
    return system, conversation


def _error_detail(error: APIStatusError) -> str:
    """The API explains an error with a type and a message; a proxy in front of it may send a page instead."""
    if error.type and error.api_message:
        return f" ({error.type}): {error.api_message}"
    return f": {error.response.text[:200]}"
