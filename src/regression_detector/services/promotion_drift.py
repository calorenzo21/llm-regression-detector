"""Check a Suite for Promotion drift: read its Baselines from the git history of its Baseline file, measure how far
their accuracy fell across its window, and alert when that is past its threshold."""

from collections.abc import Callable
from dataclasses import dataclass
from itertools import islice
from pathlib import Path

from ..clients.notifiers import Notifier
from ..domain.promotion_drift import promotion_trend
from ..reporting.drift_alert import promotion_drift_alert
from ..reporting.markdown import render_promotion_drift_markdown
from ..repositories.baseline_file import BASELINE_FILE, baseline_history
from ..repositories.reports import write_report
from ..repositories.suite_files import load_suite, suite_directory
from .alerts import send_alert
from .summaries import PromotionDriftSummary


@dataclass(frozen=True)
class PromotionDriftRequest:
    # The Suite's name: its directory under suites/
    suite: str
    # Where the Markdown report goes, for the PR comment of a Promotion
    out_dir: Path = Path("reports")


class PromotionDrift:
    """Measures the trend of a Suite's Baselines, and alerts when it is Promotion drift."""

    def __init__(self, notifier_for: Callable[[], Notifier]) -> None:
        """`notifier_for` builds where the alert goes, once there is one to send."""
        self._notifier_for = notifier_for

    async def run(self, request: PromotionDriftRequest) -> PromotionDriftSummary:
        """Measure the trend, write its Markdown report, and alert when it is Promotion drift.

        The window and the threshold are the Suite's, as its suite.yaml
        declares them now. Only the versions of the Baseline file the window
        needs are read from git. An alert that can't be delivered is reported
        in the summary rather than raised.
        """
        directory = suite_directory(request.suite)
        suite = load_suite(directory)
        policy = suite.promotion_drift
        baseline_file = directory / BASELINE_FILE
        trend = promotion_trend(list(islice(baseline_history(baseline_file), policy.window)), policy)
        report = write_report(
            request.out_dir / f"{suite.name}.promotion-drift.md",
            render_promotion_drift_markdown(suite.name, baseline_file, trend),
        )
        alert = None
        if trend.detected:
            alert = await send_alert(self._notifier_for, tuple(promotion_drift_alert(suite.name, trend)))
        return PromotionDriftSummary(suite=suite.name, baseline_file=baseline_file, trend=trend, report=report, alert=alert)
