"""The Judge: grades how well a predicted summary captures the email, from 1 to 5.

The category is scored by exact match, but two summaries can say the same
thing in different words ("asks for a refund", "wants their money back"). An
LLM with a rubric turns that fuzzy judgement into a number.

Known bias: by default the Judge is the model that classifies, which favours
its own wording. JUDGE__MODEL in the environment sets another model.
"""

from .models import Message

# In Spanish, like the Golden dataset it grades: M4 translates both, with the labels below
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


def verdict_messages(email: str, reference_summary: str, predicted_summary: str) -> list[Message]:
    """The conversation that asks the Judge for a JudgeVerdict on `predicted_summary`."""
    return [
        Message(role="system", content=RUBRIC),
        Message(
            role="user",
            content=(
                f"EMAIL:\n{email}\n\nRESUMEN DE REFERENCIA:\n{reference_summary}\n\nRESUMEN A EVALUAR:\n{predicted_summary}"
            ),
        ),
    ]
