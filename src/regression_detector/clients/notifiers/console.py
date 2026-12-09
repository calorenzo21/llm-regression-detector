"""Prints the alert: the destination when no Slack webhook is configured."""

from collections.abc import Sequence

from .base import Notifier


class ConsoleNotifier(Notifier):
    async def send(self, lines: Sequence[str]) -> None:
        print("\n".join(line.replace("*", "") for line in lines))

    async def aclose(self) -> None:
        """The console needs no closing."""
