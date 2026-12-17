"""The alerts a check for drift sends: lines with Slack's *bold* markup, which a console shows without it."""

from datetime import UTC

from ..domain.baseline_gate import BaselineComparison
from ..domain.promotion_drift import PromotionTrend
from ..domain.records import RunRecord


def provider_drift_alert(baseline: RunRecord, candidate: RunRecord, comparison: BaselineComparison) -> list[str]:
    """What a Run of the Baseline's own Variant found against that Baseline: the Gate status, the scores, and every
    Signal behind the status."""
    diff, decision, variant = comparison.diff, comparison.decision, candidate.variant
    lines = [
        f"*Provider drift in Suite {candidate.suite.name}: Gate status {decision.status.upper()}*",
        f"Variant {variant.provider} {variant.model} ({variant.fingerprint[:12]}), unchanged since its Baseline of "
        f"{baseline.created_at:%Y-%m-%d}",
        f"Accuracy {diff.baseline_accuracy:.2%} → {diff.candidate_accuracy:.2%} ({diff.global_delta * 100:+.2f} pts)",
    ]
    lines.extend(f"{signal.status.upper()}: {signal.describe()}" for signal in decision.signals)
    return lines


def promotion_drift_alert(suite: str, trend: PromotionTrend) -> list[str]:
    """What the trend of a Suite's Baselines found: how far their accuracy fell, each Baseline's, and the commits that
    promoted the first and the last. For a trend that is Promotion drift."""
    first, last = trend.baselines[0], trend.baselines[-1]
    return [
        f"*Promotion drift in Suite {suite}: accuracy fell {trend.fall:.2f} pts across the last {len(trend.baselines)} "
        "Baselines*",
        f"Past the {trend.policy.threshold:g} pts threshold, though each Promotion passed the gate",
        "Each Baseline, the oldest first: " + " → ".join(f"{promoted.baseline.accuracy:.2%}" for promoted in trend.baselines),
        f"From commit {first.commit[:12]} ({first.committed_at.astimezone(UTC):%Y-%m-%d}) "
        f"to commit {last.commit[:12]} ({last.committed_at.astimezone(UTC):%Y-%m-%d})",
    ]
