"""LLM-as-judge: puntúa la relevancia del resumen generado (1-5).

La categoría se puntúa con match exacto (binario), pero un resumen no admite
igualdad exacta: "pide un reembolso" y "solicita la devolución" son el mismo
resumen. Un LLM con rúbrica convierte ese juicio difuso en un número.

Sesgo conocido: por defecto el judge es el mismo modelo que clasifica
(self-preference). Mitigación disponible vía JUDGE__MODEL en el entorno.
"""

from .models import Messages

RUBRIC = """Eres un evaluador estricto de resúmenes de emails de soporte al cliente.

Recibirás el EMAIL original, un RESUMEN DE REFERENCIA escrito por un humano y un
RESUMEN A EVALUAR generado por un sistema. Puntúa el RESUMEN A EVALUAR del 1 al 5:

5 — Captura la petición principal con fidelidad total; una frase; sin inventar nada.
4 — Captura la petición principal; imprecisión menor de matiz o longitud.
3 — Captura el tema pero pierde la petición concreta, o añade detalle no pedido.
2 — Parcialmente relacionado: confunde la intención principal del cliente.
1 — Irrelevante, incorrecto o inventa información que no está en el email.

Reglas:
- Juzga contra el EMAIL; la referencia es una guía de qué importa, no la única redacción válida.
- No premies parecido literal con la referencia: premia fidelidad a la intención del cliente.
- Sé conciso en el razonamiento (una frase)."""


def verdict_messages(email: str, reference_summary: str, predicted_summary: str) -> list[Messages]:
    """The conversation that asks the Judge for a JudgeVerdict on `predicted_summary`."""
    return [
        Messages(role="system", content=RUBRIC),
        Messages(
            role="user",
            content=(
                f"EMAIL:\n{email}\n\nRESUMEN DE REFERENCIA:\n{reference_summary}\n\nRESUMEN A EVALUAR:\n{predicted_summary}"
            ),
        ),
    ]
