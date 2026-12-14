"""Ollama's chat API over HTTP: the free local provider."""

import asyncio
from collections.abc import Sequence
from time import perf_counter

import httpx2
from pydantic import BaseModel, ValidationError

from ...domain.models import CallStats, Message
from ...exceptions import InvalidOutputError, LLMTransportError
from .base import LLMClient, LLMResponse


class _Message(BaseModel):
    content: str = ""


class _ChatResponse(BaseModel):
    """The fields this adapter reads from a non-streamed /api/chat response."""

    message: _Message
    total_duration: int | None = None  # nanoseconds
    prompt_eval_count: int | None = None
    eval_count: int | None = None


class OllamaClient(LLMClient):
    def __init__(
        self,
        host: str,
        model: str,
        timeout_seconds: float,
        transport: httpx2.AsyncBaseTransport | None = None,
        temperature: float | None = None,
    ) -> None:
        self.model = model
        self._host = host
        # 0 by default: deterministic answers, so a delta between Runs is signal rather than sampling noise
        self._temperature = 0 if temperature is None else temperature
        self._timeout_seconds = timeout_seconds
        # httpx2 bounds each phase of a request; _post_chat also bounds the whole call
        self._http = httpx2.AsyncClient(base_url=host, timeout=timeout_seconds, transport=transport)

    async def complete[T: BaseModel](self, messages: Sequence[Message], output_schema: type[T]) -> LLMResponse[T]:
        start = perf_counter()
        response = await self._post_chat(
            {
                "model": self.model,
                "messages": list(messages),
                "stream": False,
                # Ollama constrains the answer to this JSON schema
                "format": output_schema.model_json_schema(),
                "options": {"temperature": self._temperature},
            }
        )
        wall_ms = (perf_counter() - start) * 1000

        try:
            chat = _ChatResponse.model_validate_json(response.content)
        except ValidationError as exc:
            raise LLMTransportError(f"Ollama at {self._host} sent something other than a chat response") from exc
        try:
            output = output_schema.model_validate_json(chat.message.content)
        except ValidationError as exc:
            raise InvalidOutputError(
                f"{self.model} answered outside the {output_schema.__name__} schema: {chat.message.content[:200]!r}"
            ) from exc

        stats = CallStats(
            # Ollama reports the real duration; the wall clock is the fallback
            latency_ms=chat.total_duration / 1_000_000 if chat.total_duration else wall_ms,
            input_tokens=chat.prompt_eval_count,
            output_tokens=chat.eval_count,
        )
        return LLMResponse(output=output, stats=stats)

    async def _post_chat(self, body: dict[str, object]) -> httpx2.Response:
        try:
            async with asyncio.timeout(self._timeout_seconds):
                response = await self._http.post("/api/chat", json=body)
        except TimeoutError as exc:
            raise LLMTransportError(f"Ollama at {self._host} did not answer within {self._timeout_seconds:g}s") from exc
        except httpx2.HTTPError as exc:
            raise LLMTransportError(f"Could not reach Ollama at {self._host}: {type(exc).__name__} {exc}".strip()) from exc
        if response.is_error:
            raise LLMTransportError(f"Ollama at {self._host} answered HTTP {response.status_code}: {_error_detail(response)}")
        return response

    async def aclose(self) -> None:
        await self._http.aclose()


def _error_detail(response: httpx2.Response) -> str:
    """Ollama explains a refusal in an "error" field, such as a model that isn't pulled."""
    try:
        detail = response.json().get("error")
    except ValueError:
        detail = None
    return str(detail) if detail else response.text[:200]
