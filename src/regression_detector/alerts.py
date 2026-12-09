"""The alert for a gate result. The configured Notifier delivers it: Slack or the console."""

from .clients.notifiers import Notifier
from .models import EvalRun, RunDiff, RunStatus

_STATUS_META = {
    RunStatus.OK: ("✅", "Sin regresiones"),
    RunStatus.WARNING: ("⚠️", "Regresión detectada — revisar antes de mergear"),
    RunStatus.CRITICAL: ("🚨", "REGRESIÓN CRÍTICA — merge bloqueado"),
}


def build_alert_lines(
    status: RunStatus,
    diff: RunDiff,
    previous: EvalRun,
    current: EvalRun,
    report_path: str | None = None,
) -> list[str]:
    from .metrics import accuracy  # import local para evitar ciclo en tiempo de carga

    emoji, headline = _STATUS_META[status]
    acc_prev = accuracy(previous.result_cases)
    acc_curr = accuracy(current.result_cases)

    lines = [
        f"{emoji} *Eval de regresión — {status.upper()}*",
        headline,
        f"Accuracy: {acc_prev:.2%} → {acc_curr:.2%} (Δ {diff.global_delta * 100:+.2f} pts)",
        f"Regresiones: {len(diff.regressions_list)} · Mejoras: {len(diff.improvements_list)}",
        f"Cambio: modelo {previous.model} → {current.model} · prompt v{previous.prompt_version} → v{current.prompt_version}",
    ]
    if diff.regressions_list:
        casos = ", ".join(cd.current.case_id for cd in diff.regressions_list[:5])
        lines.append(f"Casos rotos: {casos}")
    if report_path:
        lines.append(f"Reporte completo: {report_path}")
    return lines


async def notify(
    notifier: Notifier,
    status: RunStatus,
    diff: RunDiff,
    previous: EvalRun,
    current: EvalRun,
    report_path: str | None = None,
) -> None:
    await notifier.send(build_alert_lines(status, diff, previous, current, report_path))
