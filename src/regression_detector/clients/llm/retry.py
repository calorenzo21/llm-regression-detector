"""How an LLM client retries a call that failed for a reason that may pass: exponential backoff, or the provider's
Retry-After when it sends one."""

import asyncio
import logging
import math
import random
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime

from ...exceptions import LLMTransportError

logger = logging.getLogger(__name__)

# What a retry waits on: asyncio.sleep, or a test's clock
Sleep = Callable[[float], Awaitable[None]]


class TransientError(LLMTransportError):
    """A failed call that may succeed if made again: a timeout, a dropped connection, a rate limit or a server error."""

    def __init__(self, message: str, retry_after: float | None = None) -> None:
        super().__init__(message)
        # The seconds the provider asked to wait before the next call, when it said
        self.retry_after = retry_after


def is_transient(status: int) -> bool:
    """Whether a response of this HTTP status may succeed if the call is made again."""
    return status in (408, 429) or status >= 500


def retry_after(headers: Mapping[str, str]) -> float | None:
    """The seconds a Retry-After header asks to wait, in seconds or as an HTTP date; None without a usable one."""
    value = headers.get("retry-after")
    if value is None:
        return None
    try:
        seconds = float(value)
    except ValueError:
        try:
            until = parsedate_to_datetime(value)
        except (TypeError, ValueError):
            return None
        # A date without a zone is in UTC, as HTTP dates are
        until = until if until.tzinfo is not None else until.replace(tzinfo=UTC)
        return max((until - datetime.now(UTC)).total_seconds(), 0.0)
    return seconds if math.isfinite(seconds) and seconds >= 0 else None


@dataclass(frozen=True)
class RetryPolicy:
    """Retry a call that raised TransientError up to `max_retries` times.

    Each retry waits the backoff, `base_delay_seconds` doubled at each retry
    up to `max_delay_seconds`, with half of it random so calls that failed
    together don't retry together. A provider's Retry-After replaces the
    backoff and is waited exactly; one longer than `max_delay_seconds` stops
    the retries at once, so a call never waits longer than the cap.
    """

    max_retries: int
    base_delay_seconds: float
    max_delay_seconds: float
    sleep: Sleep = asyncio.sleep

    async def call[T](self, attempt: Callable[[], Awaitable[T]]) -> T:
        """The result of `attempt`, made again after each TransientError until the retries run out.

        Raises LLMTransportError when they do, saying how many there were.
        """
        retries = 0
        while True:
            try:
                return await attempt()
            except TransientError as error:
                if retries == self.max_retries:
                    if retries == 0:
                        raise
                    raise LLMTransportError(f"{error} (gave up after {retries} retries)") from error
                retries += 1
                if error.retry_after is not None and error.retry_after > self.max_delay_seconds:
                    raise LLMTransportError(
                        f"{error}, and asked to wait {error.retry_after:g}s before retrying, longer than "
                        f"LLM__RETRY_MAX_DELAY_SECONDS ({self.max_delay_seconds:g}s)"
                    ) from error
                delay = error.retry_after if error.retry_after is not None else self._backoff(retries)
                logger.warning("%s. Retry %d of %d in %.1fs.", error, retries, self.max_retries, delay)
                await self.sleep(delay)

    def _backoff(self, retry: int) -> float:
        """The wait before the `retry`-th retry, the first being 1: between half and all of the doubled delay."""
        delay = min(self.base_delay_seconds * 2.0 ** (retry - 1), self.max_delay_seconds)
        return delay / 2 + random.uniform(0, delay / 2)  # noqa: S311 (jitter, not cryptography)
