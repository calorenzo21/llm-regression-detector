"""The alert a check for Provider drift sends: lines with Slack's *bold* markup, which a console shows without it."""

from ..domain.baseline_gate import BaselineComparison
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
