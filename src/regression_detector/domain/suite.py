"""Suites and Variants: what a Run measures, and what it evaluates.

A Suite is a Golden dataset, its Scorers, its gate thresholds and when the
trend of its Baselines is Promotion drift. Its version
identifies what it measures, so a Baseline is comparable only with Candidate
runs of the same Suite version. A Variant is the prompt, provider, model and
parameters a Run evaluates; its fingerprint identifies it.
"""

import hashlib
import json
from collections import Counter
from enum import StrEnum
from typing import Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, SerializerFunctionWrapHandler, model_serializer, model_validator

from .models import Category, Dataset, Price, PromptConfig


def _digest(content: Any) -> str:
    """The SHA-256 of `content` as canonical JSON, so equal content always hashes alike."""
    canonical = json.dumps(content, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode()).hexdigest()


class Thresholds(BaseModel):
    """How far the scores may drop before the gate warns or blocks.

    Accuracy drops in percentage points, and a drop past its threshold
    triggers. The Judge mean drops on its 1-5 scale, and a drop of its
    threshold or more triggers.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    # A drop in overall accuracy past it warns
    warning: float = Field(default=3, ge=0, le=100)
    # A drop in overall accuracy past it blocks
    critical: float = Field(default=8, ge=0, le=100)
    # A single category's drop past it blocks even when overall accuracy rises: a Category collapse
    category_collapse: float = Field(default=25, ge=0, le=100)
    # A drop in the Judge mean of this much or more warns
    judge_mean_warning: float = Field(default=0.3, gt=0, le=4)
    # A drop in the Judge mean of this much or more blocks
    judge_mean_critical: float = Field(default=0.6, gt=0, le=4)


class PromotionDriftPolicy(BaseModel):
    """When the trend of a Suite's Baselines is Promotion drift: their accuracy fell more than `threshold` points
    across the last `window` of them."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    # How many of the latest Baselines the trend spans, the current one included
    window: int = Field(default=7, ge=2)
    # A fall in overall accuracy past it, in percentage points, is Promotion drift
    threshold: float = Field(default=8, ge=0, le=100)


class Provider(StrEnum):
    ANTHROPIC = "anthropic"
    OLLAMA = "ollama"


class JudgeScorer(BaseModel):
    """The Judge: an LLM that grades each case's summary against the expected one, from 1 to 5, with its rubric.

    Its provider and model are part of what the Suite measures: another
    Judge's scores don't compare with the Baseline's.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    provider: Provider = Provider.ANTHROPIC
    model: str = Field(default="claude-sonnet-5-5", min_length=1)
    # The system prompt that tells the Judge how to grade
    rubric: str = Field(min_length=1)


class Scorers(BaseModel):
    """The rules that grade each case's output."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    # The predicted category must equal the expected one
    category: Literal["exact-match"] = "exact-match"
    # None for a Suite without a Judge, whose outputs have no summary to grade
    judge: JudgeScorer | None = None


class Suite(BaseModel):
    """A feature under test: its Golden dataset, its Scorers and its gate thresholds."""

    model_config = ConfigDict(frozen=True)

    name: str
    # The categories the category Scorer grades, in the order the reports list them
    categories: tuple[Category, ...]
    scorers: Scorers
    thresholds: Thresholds
    promotion_drift: PromotionDriftPolicy = Field(default_factory=PromotionDriftPolicy)
    # How many times every Run executes each case, each repeat a vote for its category (ADR-0003)
    repeats: int = Field(default=3, ge=1)
    golden_dataset: Dataset

    @model_validator(mode="after")
    def _cases_fit_the_suite(self) -> Self:
        cases = self.golden_dataset.cases
        if not cases:
            raise ValueError("the Golden dataset has no cases")
        if len(set(self.categories)) != len(self.categories):
            raise ValueError("categories are declared more than once")
        repeated = [case_id for case_id, count in Counter(case.id for case in cases).items() if count > 1]
        if repeated:
            raise ValueError(f"case {repeated[0]} appears more than once in the Golden dataset")
        for case in cases:
            if case.expected_category not in self.categories:
                raise ValueError(f"case {case.id} expects {case.expected_category}, which is not among the Suite's categories")
        return self

    @property
    def version(self) -> str:
        """The hash of what the Suite measures: its Golden dataset and its Scorers, the Judge's rubric, provider and model
        included.

        The thresholds, the Promotion drift policy and the repeats are left
        out, so tuning the gate keeps the Baseline comparable. The cases are
        sorted by id, so reordering the lines of the Golden dataset changes
        nothing. A Suite without a Judge hashes as it did before Judges were
        Scorers.
        """
        return _digest(
            {
                "golden_dataset": sorted(
                    (case.model_dump(mode="json") for case in self.golden_dataset.cases), key=lambda case: case["id"]
                ),
                "scorers": self.scorers.model_dump(mode="json", exclude_none=True),
            }
        )


class Parameters(BaseModel):
    """The sampling parameters a Variant calls its model with. One left out takes its provider adapter's default."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    temperature: float | None = Field(default=None, ge=0, le=2)

    @model_serializer(mode="wrap")
    def _declared_only(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        """The parameters as variant.yaml declares them: one left out stays out of the files and the fingerprint."""
        return {name: value for name, value in handler(self).items() if value is not None}


class Variant(BaseModel):
    """The prompt, provider, model and parameters a Run evaluates, as a variant.yaml declares them."""

    model_config = ConfigDict(frozen=True)

    # The prompt file's path as declared, relative to the variant.yaml that names it
    prompt_file: str
    provider: Provider
    model: str
    parameters: Parameters
    # The prompt file's content
    prompt: PromptConfig
    # None when variant.yaml declares none, which leaves the Estimated cost unavailable
    price: Price | None = None

    @model_validator(mode="after")
    def _parameters_fit_the_provider(self) -> Self:
        if self.provider is Provider.ANTHROPIC and self.parameters.temperature is not None:
            raise ValueError(f"{self.provider} takes no temperature: the Messages API rejects sampling parameters")
        return self

    @property
    def fingerprint(self) -> str:
        """The hash of what the Variant sends: the prompt's content, the provider, the model and the parameters.

        The prompt file's name, its declared version and its timestamp are
        left out: renaming a file changes nothing the model sees. So is the
        Price, which changes only what the calls cost.
        """
        return _digest(
            {
                "prompt": {
                    "system_prompt": self.prompt.system_prompt,
                    "few_shots": [example.model_dump(mode="json") for example in self.prompt.few_shots],
                },
                "provider": self.provider,
                "model": self.model,
                "parameters": self.parameters.model_dump(mode="json"),
            }
        )
