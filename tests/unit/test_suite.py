"""Suite version and Variant fingerprint: what makes a Baseline comparable with a Candidate run."""

from datetime import UTC, datetime

import pytest

from regression_detector.domain.models import Category, Dataset, DatasetCase, Difficulty, Example, Price, PromptConfig
from regression_detector.domain.suite import (
    JudgeScorer,
    Parameters,
    PromotionDriftPolicy,
    Provider,
    Scorers,
    Suite,
    Thresholds,
    Variant,
)

B, T = Category.BILLING, Category.TECHNICAL


def _case(case_id: str, category: Category, summary: str = "The customer asks for something.") -> DatasetCase:
    return DatasetCase(
        id=case_id,
        email=f"Email {case_id}.",
        expected_category=category,
        expected_summary=summary,
        difficulty=Difficulty.EASY,
    )


CASES = [_case("b-001", B), _case("t-001", T)]


JUDGE = JudgeScorer(provider=Provider.ANTHROPIC, model="claude-sonnet-5-5", rubric="Grade the summary from 1 to 5.")


def _suite(
    cases: list[DatasetCase] = CASES,
    thresholds: Thresholds | None = None,
    repeats: int = 3,
    judge: JudgeScorer | None = None,
    promotion_drift: PromotionDriftPolicy | None = None,
) -> Suite:
    return Suite(
        name="email-triage",
        categories=(B, T),
        scorers=Scorers(judge=judge),
        thresholds=thresholds or Thresholds(),
        promotion_drift=promotion_drift or PromotionDriftPolicy(),
        repeats=repeats,
        golden_dataset=Dataset(hash="file-hash", cases=cases),
    )


def test_changing_a_threshold_keeps_the_suite_version():
    tuned = _suite(thresholds=Thresholds(warning=1, critical=5, category_collapse=40))

    assert tuned.version == _suite().version


def test_changing_the_judge_thresholds_keeps_the_suite_version():
    tuned = _suite(thresholds=Thresholds(judge_mean_warning=0.5, judge_mean_critical=1), judge=JUDGE)

    assert tuned.version == _suite(judge=JUDGE).version


def test_changing_the_promotion_drift_window_or_threshold_keeps_the_suite_version():
    tuned = _suite(promotion_drift=PromotionDriftPolicy(window=3, threshold=2))

    assert tuned.promotion_drift == PromotionDriftPolicy(window=3, threshold=2)
    assert tuned.version == _suite().version


def test_changing_the_repeats_keeps_the_suite_version():
    assert _suite(repeats=5).version == _suite(repeats=3).version


def test_changing_a_case_changes_the_suite_version():
    edited = _suite(cases=[_case("b-001", B, summary="The customer wants a refund."), _case("t-001", T)])

    assert edited.version != _suite().version


def test_adding_a_case_changes_the_suite_version():
    grown = _suite(cases=[*CASES, _case("b-002", B)])

    assert grown.version != _suite().version


def test_the_order_of_the_cases_in_the_file_leaves_the_suite_version_alone():
    assert _suite(cases=list(reversed(CASES))).version == _suite().version


def test_declaring_a_judge_changes_the_suite_version():
    assert _suite(judge=JUDGE).version != _suite().version


@pytest.mark.parametrize(
    "changed",
    [
        JudgeScorer(provider=Provider.ANTHROPIC, model="claude-sonnet-5-5", rubric="Grade the summary from 1 to 10."),
        JudgeScorer(provider=Provider.OLLAMA, model="claude-sonnet-5-5", rubric="Grade the summary from 1 to 5."),
        JudgeScorer(provider=Provider.ANTHROPIC, model="claude-opus-5-5", rubric="Grade the summary from 1 to 5."),
    ],
    ids=["rubric", "provider", "model"],
)
def test_changing_the_judges_rubric_provider_or_model_changes_the_suite_version(changed):
    """Another Judge's scores don't compare with the Baseline's, so its Suite version differs."""
    assert _suite(judge=changed).version != _suite(judge=JUDGE).version


def test_the_judge_runs_on_claude_sonnet_unless_the_suite_says_otherwise():
    judge = JudgeScorer(rubric="Grade the summary from 1 to 5.")

    assert (judge.provider, judge.model) == (Provider.ANTHROPIC, "claude-sonnet-5-5")


def _prompt(system_prompt: str = "Classify the support email.", version: int = 1) -> PromptConfig:
    return PromptConfig(
        version=version,
        timestamp=datetime(2026, 1, 1, tzinfo=UTC),
        system_prompt=system_prompt,
        few_shots=[Example(email="I was charged twice.", category="billing", summary="A double charge.")],
        hash=f"file-hash-{version}-{system_prompt}",
    )


def _variant(
    prompt: PromptConfig | None = None,
    prompt_file: str = "prompts/classifier_v1.yaml",
    model: str = "qwen2.5:7b",
    temperature: float = 0,
    price: Price | None = None,
) -> Variant:
    return Variant(
        prompt_file=prompt_file,
        provider=Provider.OLLAMA,
        model=model,
        parameters=Parameters(temperature=temperature),
        prompt=prompt or _prompt(),
        price=price,
    )


@pytest.mark.parametrize(
    "changed",
    [
        _variant(prompt=_prompt(system_prompt="Sort the support email.")),
        _variant(prompt=_prompt().model_copy(update={"few_shots": []})),
        _variant(model="llama3.1:8b"),
        _variant(temperature=0.7),
    ],
    ids=["system prompt", "few-shot examples", "model", "parameters"],
)
def test_changing_the_prompt_content_the_model_or_a_parameter_changes_the_fingerprint(changed):
    assert changed.fingerprint != _variant().fingerprint


def test_the_prompt_files_name_and_metadata_leave_the_fingerprint_alone():
    renamed = _variant(prompt=_prompt(version=2), prompt_file="prompts/classifier_v2.yaml")

    assert renamed.fingerprint == _variant().fingerprint


def test_the_price_leaves_the_fingerprint_alone():
    priced = _variant(price=Price(input_usd_per_mtok=1, output_usd_per_mtok=5))
    repriced = _variant(price=Price(input_usd_per_mtok=3, output_usd_per_mtok=15))

    assert priced.fingerprint == repriced.fingerprint == _variant().fingerprint
