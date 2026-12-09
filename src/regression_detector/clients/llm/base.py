"""The interface every LLM provider sits behind."""

from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Self

from pydantic import BaseModel

from ...domain.models import CallStats, Messages


@dataclass(frozen=True)
class LLMResponse[T: BaseModel]:
    output: T
    stats: CallStats


class LLMClient(ABC):
    """One model of one provider, answering conversations in a requested schema.

    A client holds a connection pool: use it as an async context manager, or
    call `aclose()` when done.
    """

    model: str

    @abstractmethod
    async def complete[T: BaseModel](self, messages: Sequence[Messages], output_schema: type[T]) -> LLMResponse[T]:
        """Answer the conversation with an instance of `output_schema`.

        Raises InvalidOutputError when the answer does not parse into the
        schema, and LLMTransportError when no answer arrives.
        """

    @abstractmethod
    async def aclose(self) -> None: ...

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        await self.aclose()
