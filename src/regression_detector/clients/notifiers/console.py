"""Shows the alert on the console: the destination when no Slack webhook is configured."""

from collections.abc import Callable, Sequence

from .base import Notifier


class ConsoleNotifier(Notifier):
    def __init__(self, show: Callable[[str], None]) -> None:
        """`show` puts text on the console. The CLI supplies it, so the alert lands where the command's output does."""
        self._show = show

    async def send(self, lines: Sequence[str]) -> None:
        # A console shows Slack's *bold* markup literally
        self._show("\n".join(line.replace("*", "") for line in lines))

    async def aclose(self) -> None:
        """The console needs no closing."""
