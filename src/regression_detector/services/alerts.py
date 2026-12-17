"""Send the alert a check for drift found."""

from collections.abc import Callable

from ..clients.notifiers import Notifier
from ..exceptions import NotificationError
from .summaries import Alert


async def send_alert(notifier_for: Callable[[], Notifier], lines: tuple[str, ...]) -> Alert:
    """Send `lines` through the notifier `notifier_for` builds.

    An alert that can't be delivered comes back with its error rather than
    raised, so what the check found is never lost to it.
    """
    try:
        async with notifier_for() as notifier:
            await notifier.send(lines)
    except NotificationError as error:
        return Alert(lines=lines, error=str(error))
    return Alert(lines=lines)
