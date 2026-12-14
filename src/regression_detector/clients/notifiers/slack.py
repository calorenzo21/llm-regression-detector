"""Posts the alert to a Slack incoming webhook."""

from collections.abc import Sequence

import httpx2

from ...exceptions import NotificationError
from .base import Notifier

TIMEOUT_SECONDS = 10


class SlackNotifier(Notifier):
    def __init__(self, webhook_url: str, transport: httpx2.AsyncBaseTransport | None = None) -> None:
        self._webhook_url = webhook_url
        self._http = httpx2.AsyncClient(timeout=TIMEOUT_SECONDS, transport=transport)

    async def send(self, lines: Sequence[str]) -> None:
        try:
            response = await self._http.post(self._webhook_url, json={"text": "\n".join(lines)})
        except httpx2.HTTPError as exc:
            # The webhook URL is a secret, so the message never includes it
            raise NotificationError(f"could not reach Slack ({type(exc).__name__})") from exc
        if response.is_error:
            raise NotificationError(f"Slack answered HTTP {response.status_code}")

    async def aclose(self) -> None:
        await self._http.aclose()
