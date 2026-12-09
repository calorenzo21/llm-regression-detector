"""The interface every alert destination sits behind."""

from abc import ABC, abstractmethod
from collections.abc import Sequence
from typing import Self


class Notifier(ABC):
    """Delivers an alert, given as lines with Slack's *bold* markup."""

    @abstractmethod
    async def send(self, lines: Sequence[str]) -> None:
        """Deliver the alert, or raise NotificationError."""

    @abstractmethod
    async def aclose(self) -> None:
        """Release what the notifier holds open."""

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        await self.aclose()
