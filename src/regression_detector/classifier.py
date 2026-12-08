from .config import default_model
from .llm import structured_chat
from .models import CallStats, ClassifierOutput, Messages, PromptConfig


def get_messages(email: str, prompt: PromptConfig) -> list[Messages]:
    messages: list[Messages] = []

    if prompt.system_prompt:
        messages.append(Messages(role="system", content=prompt.system_prompt))

    for m in prompt.few_shots:
        messages.append(Messages(role="user", content=m.email))
        messages.append(
            Messages(
                role="assistant",
                # Validated here, not at prompt load: an invalid example category fails on first use
                content=ClassifierOutput.model_validate({"category": m.category, "summary": m.summary}).model_dump_json(),
            )
        )

    messages.append(Messages(role="user", content=email))
    return messages


def classify(
    email: str,
    prompt: PromptConfig,
    model: str | None = None,
) -> tuple[ClassifierOutput, CallStats]:
    messages = get_messages(email=email, prompt=prompt)
    return structured_chat(
        model=model or default_model(),
        messages=messages,
        output_model=ClassifierOutput,
    )


def classifier(email: str, prompt: PromptConfig, model: str | None = None) -> ClassifierOutput:
    """Alias retrocompatible: devuelve solo la salida, sin métricas."""
    output, _ = classify(email, prompt, model)
    return output
