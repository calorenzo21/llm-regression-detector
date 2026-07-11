from .models import ClassifierOutput, PromptConfig, Messages
from ollama import chat

def get_messages(email: str, prompt: PromptConfig) -> list[Messages]:
    messages: list[Messages] = []
    
    if prompt.system_prompt:
        messages.append(Messages(role='system', content=prompt.system_prompt))

    if prompt.few_shots:
        for m in prompt.few_shots:
            messages.append(Messages(role='user', content=m.email))
            messages.append(Messages(
                role='assistant', 
                content=ClassifierOutput(category=m.category, summary=m.summary).model_dump_json()
            ))
    
    messages.append(Messages(role='user', content=email))
    return messages


def classifier(email: str, prompt: PromptConfig, model: str = 'qwen2.5:7b') -> ClassifierOutput:
    messages = get_messages(email=email, prompt=prompt)
    response = chat(
        model=model,
        messages=messages,
        format=ClassifierOutput.model_json_schema(),
        options={'temperature': 0}
    )
    result = ClassifierOutput.model_validate_json(response.message.content)
    return result