"""The alert for a gate result. A Notifier from clients/notifiers delivers it."""

from ..domain.metrics import accuracy
from ..domain.models import EvalRun, GateStatus, RunDiff

_HEADLINES = {
    GateStatus.OK: "No Regressions",
    GateStatus.WARNING: "Regression detected: review before merging",
    GateStatus.CRITICAL: "Critical Regression: merge blocked",
}


def build_alert_lines(
    status: GateStatus,
    diff: RunDiff,
    previous: EvalRun,
    current: EvalRun,
    report_path: str | None = None,
) -> list[str]:
    acc_prev = accuracy(previous.result_cases)
    acc_curr = accuracy(current.result_cases)

    lines = [
        f"*Regression gate: {status.upper()}*",
        _HEADLINES[status],
        f"Accuracy: {acc_prev:.2%} → {acc_curr:.2%} ({diff.global_delta * 100:+.2f} pts)",
        f"Regressions: {len(diff.regressions_list)} · Improvements: {len(diff.improvements_list)}",
        f"Change: model {previous.model} → {current.model} · prompt v{previous.prompt_version} → v{current.prompt_version}",
    ]
    if diff.regressions_list:
        cases = ", ".join(cd.current.case_id for cd in diff.regressions_list[:5])
        lines.append(f"Regressed cases: {cases}")
    if report_path:
        lines.append(f"Full report: {report_path}")
    return lines
