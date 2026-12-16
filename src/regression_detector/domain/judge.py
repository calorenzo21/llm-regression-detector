"""The Judge: grades how well a predicted summary captures the email, from 1 to 5, with its Suite's rubric.

The category is scored by exact match, but two summaries can say the same
thing in different words ("asks for a refund", "wants their money back"). An
LLM with a rubric turns that fuzzy judgement into a number.

The Suite declares the Judge's rubric, provider and model, so the Judge can run
on another model than the Variant's: a model grading its own summaries favours
its own wording.
"""

from .models import Message


def verdict_messages(rubric: str, email: str, reference_summary: str, predicted_summary: str) -> list[Message]:
    """The conversation that asks the Judge for a JudgeVerdict on `predicted_summary`, graded by `rubric`.

    The labels are in Spanish, like the rubric that names them and the Golden
    dataset it grades: they are translated with the Suite.
    """
    return [
        Message(role="system", content=rubric),
        Message(
            role="user",
            content=(
                f"EMAIL:\n{email}\n\nRESUMEN DE REFERENCIA:\n{reference_summary}\n\nRESUMEN A EVALUAR:\n{predicted_summary}"
            ),
        ),
    ]
