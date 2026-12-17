"""Check a Suite for Provider drift: run the Variant its Baseline records again, gate that Run against the Baseline, and
alert when the Gate status is not ok."""

from collections.abc import Callable
from dataclasses import dataclass

from ..clients.notifiers import Notifier
from ..domain.models import GateStatus
from ..exceptions import NotificationError
from ..reporting.drift_alert import provider_drift_alert
from ..repositories.run_history import RunHistory
from .suite_gate import SuiteGate, SuiteGateObserver, SuiteGateRequest
from .summaries import Alert, ProviderDriftSummary


@dataclass(frozen=True)
class ProviderDriftRequest:
    # The Suite's name: its directory under suites/
    suite: str


class ProviderDrift:
    """Runs a Suite's Baseline Variant again through the gate, and alerts on what it finds."""

    def __init__(self, gate: SuiteGate, notifier_for: Callable[[], Notifier]) -> None:
        """`notifier_for` builds where the alert goes, once there is one to send."""
        self._gate = gate
        self._notifier_for = notifier_for

    async def run(
        self, request: ProviderDriftRequest, history: RunHistory | None, observer: SuiteGateObserver
    ) -> ProviderDriftSummary:
        """Gate the Run, store it in `history` unless it is None, and alert unless the Gate status is ok.

        An alert that can't be delivered is reported in the summary rather
        than raised, so the Run and its Gate status are never lost to it.
        """
        gated = await self._gate.run(SuiteGateRequest(suite=request.suite, baseline_variant=True), history, observer)
        comparison = gated.result.comparison
        if gated.baseline is None or comparison is None or comparison.decision.status is GateStatus.OK:
            return ProviderDriftSummary(gate=gated, alert=None)
        lines = tuple(provider_drift_alert(gated.baseline, gated.candidate, comparison))
        try:
            async with self._notifier_for() as notifier:
                await notifier.send(lines)
        except NotificationError as error:
            return ProviderDriftSummary(gate=gated, alert=Alert(lines=lines, error=str(error)))
        return ProviderDriftSummary(gate=gated, alert=Alert(lines=lines))
