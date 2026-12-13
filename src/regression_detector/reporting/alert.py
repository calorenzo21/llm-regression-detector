"""The alert for a gate result. A Notifier from clients/notifiers delivers it."""

from ..domain.metrics import accuracy
from ..domain.models import GateStatus, Run, RunDiff

_HEADLINES = {
    GateStatus.OK: "No Regressions",
    GateStatus.WARNING: "Regression detected: review before merging",
    GateStatus.CRITICAL: "Critical Regression: merge blocked",
}


def build_alert_lines(
    status: GateStatus,
    diff: RunDiff,
    baseline: Run,
    candidate: Run,
    report_path: str | None = None,
) -> list[str]:
    baseline_accuracy = accuracy(baseline.result_cases)
    candidate_accuracy = accuracy(candidate.result_cases)

    lines = [
        f"*Regression gate: {status.upper()}*",
        _HEADLINES[status],
        f"Accuracy: {baseline_accuracy:.2%} → {candidate_accuracy:.2%} ({diff.global_delta * 100:+.2f} pts)",
        f"Regressions: {len(diff.regressions)} · Improvements: {len(diff.improvements)}",
        f"Change: model {baseline.model} → {candidate.model} · prompt v{baseline.prompt_version} → v{candidate.prompt_version}",
    ]
    if diff.regressions:
        cases = ", ".join(case.candidate.case_id for case in diff.regressions[:5])
        lines.append(f"Regressed cases: {cases}")
    if report_path:
        lines.append(f"Full report: {report_path}")
    return lines
