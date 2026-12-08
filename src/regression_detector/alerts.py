"""Notificaciones del resultado de un eval: Slack si hay webhook, consola si no."""

import json
import urllib.request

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


def send_slack_alert(webhook_url: str, lines: list[str]) -> bool:
    # S310: the webhook URL comes from the operator's own configuration, never from user input.
    payload = json.dumps({"text": "\n".join(lines)}).encode()
    request = urllib.request.Request(  # noqa: S310
        webhook_url,
        data=payload,
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:  # noqa: S310
            status: int = response.status
            return status == 200
    except OSError:
        return False


def notify(
    status: RunStatus,
    diff: RunDiff,
    previous: EvalRun,
    current: EvalRun,
    webhook_url: str | None,
    report_path: str | None = None,
) -> None:
    lines = build_alert_lines(status, diff, previous, current, report_path)
    if webhook_url:
        ok = send_slack_alert(webhook_url, lines)
        print("📤 Alerta enviada a Slack" if ok else "⚠️  No se pudo enviar la alerta a Slack")
    else:
        print("\n".join(line.replace("*", "") for line in lines))
