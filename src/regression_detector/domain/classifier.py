"""The feature under test: the conversation that asks the LLM to classify one email."""

from .models import ClassifierOutput, Message, PromptConfig


def get_messages(email: str, prompt: PromptConfig) -> list[Message]:
    messages: list[Message] = []

    if prompt.system_prompt:
        messages.append(Message(role="system", content=prompt.system_prompt))

    for m in prompt.few_shots:
        messages.append(Message(role="user", content=m.email))
        messages.append(
            Message(
                role="assistant",
                # Validated here, not at prompt load: an invalid example category fails on first use
                content=ClassifierOutput.model_validate({"category": m.category, "summary": m.summary}).model_dump_json(),
            )
        )

    messages.append(Message(role="user", content=email))
    return messages
