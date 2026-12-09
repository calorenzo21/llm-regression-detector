from .clients.llm import LLMClient, LLMResponse
from .models import ClassifierOutput, Messages, PromptConfig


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


async def classify(llm: LLMClient, email: str, prompt: PromptConfig) -> LLMResponse[ClassifierOutput]:
    return await llm.complete(get_messages(email=email, prompt=prompt), ClassifierOutput)
