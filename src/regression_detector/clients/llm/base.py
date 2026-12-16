"""The interface every LLM provider sits behind."""

from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Self

from pydantic import BaseModel

from ...domain.models import CallStats, Message


@dataclass(frozen=True)
class LLMResponse[T: BaseModel]:
    """An answer in the requested schema, or why the answer isn't one, and what its call took either way."""

    # None when the answer does not parse into the requested schema
    output: T | None
    stats: CallStats
    # Why the answer does not parse; None when it does
    invalid: str | None = None

    def __post_init__(self) -> None:
        if (self.output is None) == (self.invalid is None):
            raise ValueError("An LLMResponse holds either an output or why there is none")


class LLMClient(ABC):
    """One model of one provider, answering conversations in a requested schema.

    A client holds a connection pool: use it as an async context manager, or
    call `aclose()` when done.
    """

    model: str

    @abstractmethod
    async def complete[T: BaseModel](self, messages: Sequence[Message], output_schema: type[T]) -> LLMResponse[T]:
        """Answer the conversation with an instance of `output_schema`.

        An answer that does not parse into the schema still comes back, with no
        output and why. Raises LLMTransportError when no answer arrives.
        """

    @abstractmethod
    async def aclose(self) -> None: ...

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        await self.aclose()
