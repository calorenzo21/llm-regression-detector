"""Posts the alert to a Slack incoming webhook."""

from collections.abc import Sequence

import httpx

from ...exceptions import NotificationError
from .base import Notifier


class SlackNotifier(Notifier):
    def __init__(
        self,
        webhook_url: str,
        timeout_seconds: float = 10,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._webhook_url = webhook_url
        self._http = httpx.AsyncClient(timeout=timeout_seconds, transport=transport)

    async def send(self, lines: Sequence[str]) -> None:
        try:
            response = await self._http.post(self._webhook_url, json={"text": "\n".join(lines)})
        except httpx.HTTPError as exc:
            # The webhook URL is a secret, so the message never includes it
            raise NotificationError(f"could not reach Slack ({type(exc).__name__})") from exc
        if response.is_error:
            raise NotificationError(f"Slack answered HTTP {response.status_code}")

    async def aclose(self) -> None:
        await self._http.aclose()
