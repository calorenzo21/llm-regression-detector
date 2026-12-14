"""The conversation that asks the LLM to classify one email: the prompt's system message and examples, then the email."""

from datetime import UTC, datetime

from regression_detector.domain.classifier import get_messages
from regression_detector.domain.models import Example, PromptConfig

EMAIL = "The export button fails with an error 500."


def _prompt(system_prompt: str = "", few_shots: list[Example] | None = None) -> PromptConfig:
    return PromptConfig(
        version=1,
        timestamp=datetime(2026, 1, 1, tzinfo=UTC),
        system_prompt=system_prompt,
        few_shots=few_shots or [],
        hash="prompt-hash",
    )


def test_each_example_is_a_user_turn_answered_by_the_assistant_before_the_email():
    prompt = _prompt(
        system_prompt="Classify the support email.",
        few_shots=[Example(email="I was charged twice.", category="billing", summary="Charged twice.")],
    )

    assert get_messages(EMAIL, prompt) == [
        {"role": "system", "content": "Classify the support email."},
        {"role": "user", "content": "I was charged twice."},
        {"role": "assistant", "content": '{"category":"billing","summary":"Charged twice."}'},
        {"role": "user", "content": EMAIL},
    ]


def test_a_prompt_without_a_system_prompt_sends_only_the_email():
    assert get_messages(EMAIL, _prompt()) == [{"role": "user", "content": EMAIL}]
