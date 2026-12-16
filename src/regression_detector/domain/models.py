from __future__ import annotations

from collections import Counter
from datetime import datetime
from enum import StrEnum
from typing import TypedDict
from uuid import UUID

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, computed_field


# ======= PROMPT ENTITY ===============
class Example(BaseModel):
    email: str
    category: str
    summary: str


class PromptConfig(BaseModel):
    version: int
    timestamp: datetime
    system_prompt: str
    few_shots: list[Example]
    hash: str


# ======================================


# ======= CLASSIFIER OUTPUT ============
class Category(StrEnum):
    BILLING = "billing"
    TECHNICAL = "technical"
    ACCOUNT = "account"
    GENERAL = "general"


class ClassifierOutput(BaseModel):
    category: Category
    summary: str


# ======================================


# ======= MESSAGES ============
class Message(TypedDict):
    role: str
    content: str


# ======================================


# ======= LLM CALL STATS ============
class CallStats(BaseModel):
    latency_ms: float
    input_tokens: int | None = None
    output_tokens: int | None = None


class Price(BaseModel):
    """What a Variant's provider charges, in USD per million input tokens and per million output tokens."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    input_usd_per_mtok: float = Field(ge=0)
    output_usd_per_mtok: float = Field(ge=0)


# ======================================


# ========== DATASET CASE ================
class Difficulty(StrEnum):
    EASY = "easy"
    MEDIUM = "medium"
    HARD = "hard"


class DatasetCase(BaseModel):
    id: str
    email: str
    expected_category: Category
    expected_summary: str
    # The Golden dataset names it expected_difficulty until M4 rewrites it
    difficulty: Difficulty = Field(validation_alias=AliasChoices("difficulty", "expected_difficulty"))
    notes: str = ""


class Dataset(BaseModel):
    hash: str
    cases: list[DatasetCase]


# ======================================


# ========== LLM-AS-JUDGE ================
class JudgeVerdict(BaseModel):
    score: int = Field(ge=1, le=5)
    reasoning: str


# ======================================


# ========== CASE RESULT ================
class Vote(BaseModel):
    """One repeat of a case: the category its call returned, and what the call took.

    The call's figures make the Run's Footprint.
    """

    model_config = ConfigDict(frozen=True)

    # None for a repeat that returned no valid category, which votes against the case
    category: Category | None
    # None where the provider didn't report them
    latency_ms: float | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None


class CaseOutcome(BaseModel):
    """How one case of a Run came out, repeat by repeat: what the Baseline file records of it.

    Its prediction, whether it passes and whether it is a Flaky case are
    derived from its votes, so a file holds them for its readers and a read
    derives them again. The gate compares the outcomes.
    """

    case_id: str
    expected_category: Category
    difficulty: Difficulty
    # One per repeat, in the order the repeats ran
    votes: tuple[Vote, ...] = Field(min_length=1)
    # The Judge's score of the summary from 1 to 5. None when the Suite has no Judge, or the Judge left the case
    # unscored: its verdict didn't parse, or the case had no majority whose summary it could grade.
    judge_score: int | None = Field(default=None, ge=1, le=5)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def predicted_category(self) -> Category | None:
        """The category more than half the votes returned, or None when none did: a case with no majority fails."""
        category, count = Counter(vote.category for vote in self.votes).most_common(1)[0]
        return category if count * 2 > len(self.votes) else None

    @computed_field  # type: ignore[prop-decorator]
    @property
    def success(self) -> bool:
        return self.predicted_category == self.expected_category

    @computed_field  # type: ignore[prop-decorator]
    @property
    def flaky(self) -> bool:
        """Whether the repeats disagree, which makes the case a Flaky case."""
        return len({vote.category for vote in self.votes}) > 1

    @property
    def invalid_votes(self) -> int:
        """How many of its repeats returned no valid category."""
        return sum(1 for vote in self.votes if vote.category is None)


class CaseResult(CaseOutcome):
    """Everything a Run measured of one case."""

    run_id: UUID
    expected_summary: str
    predicted_summary: str


class Run(BaseModel):
    id: UUID
    timestamp: datetime
    model: str
    prompt_version: int
    prompt_hash: str
    # The Golden dataset's Dataset.hash
    dataset_hash: str
    judge_model: str | None = None
    # What a Run of a Suite measured and evaluated, and the commit it ran on.
    # None for the Runs stored before Suites existed.
    suite: str | None = None
    suite_version: str | None = None
    variant_fingerprint: str | None = None
    provider: str | None = None
    source_commit: str | None = None
    # The Price the Variant declared, which with each case's tokens gives the Estimated cost.
    # None when it declared none, and for the Runs stored before Prices existed.
    price: Price | None = None
    # False for an Incomplete run: a provider failure stopped it, and its cases are the ones scored before
    complete: bool = True
    result_cases: list[CaseResult]


# ======================================


# ========== DIFF RESULT ================
class CaseDiff(BaseModel):
    """One case in the Baseline and in the Candidate run, with each Run's outcome: one that flipped, or a Flaky case."""

    baseline: CaseOutcome
    candidate: CaseOutcome

    @property
    def flaky(self) -> bool:
        """Whether the case is a Flaky case in either Run."""
        return self.baseline.flaky or self.candidate.flaky


class CategoryScore(BaseModel):
    """One category's accuracy in a Run, and how many cases it has."""

    cases: int
    accuracy: float


class CategoryDelta(BaseModel):
    """One category's accuracy in the Baseline and in the Candidate run, and how many cases it has."""

    cases: int
    baseline_accuracy: float
    candidate_accuracy: float

    @property
    def delta(self) -> float:
        return self.candidate_accuracy - self.baseline_accuracy


class Footprint(BaseModel):
    """What a Run's calls took: latency p50 and p95, total tokens and Estimated cost. None where a figure is unavailable."""

    model_config = ConfigDict(frozen=True)

    latency_p50_ms: float | None
    latency_p95_ms: float | None
    total_tokens: int | None
    estimated_cost_usd: float | None


class FigureDelta(BaseModel):
    """One Footprint figure in the Baseline and in the Candidate run. None where a Run lacks it."""

    model_config = ConfigDict(frozen=True)

    # int | float keeps a count of tokens an int
    baseline: int | float | None
    candidate: int | float | None

    @computed_field  # type: ignore[prop-decorator]
    @property
    def delta(self) -> int | float | None:
        """The Candidate run's figure minus the Baseline's, unavailable unless both have it."""
        if self.baseline is None or self.candidate is None:
            return None
        return self.candidate - self.baseline


class FootprintDelta(BaseModel):
    """Each Footprint figure in the Baseline and in the Candidate run, in the order Footprint declares them."""

    model_config = ConfigDict(frozen=True)

    latency_p50_ms: FigureDelta
    latency_p95_ms: FigureDelta
    total_tokens: FigureDelta
    estimated_cost_usd: FigureDelta

    @classmethod
    def between(cls, baseline: Footprint, candidate: Footprint) -> FootprintDelta:
        return cls.model_validate(
            {
                name: FigureDelta(baseline=getattr(baseline, name), candidate=getattr(candidate, name))
                for name in Footprint.model_fields
            }
        )


class RunDiff(BaseModel):
    # How many cases each Run has
    cases: int
    regressions: list[CaseDiff]
    improvements: list[CaseDiff]
    # Every case that is a Flaky case in either Run, flipped or not
    flaky: list[CaseDiff]
    baseline_accuracy: float
    candidate_accuracy: float
    categories: dict[Category, CategoryDelta]
    # Each Run's Judge mean, over the cases the Judge scored: None for a Run it scored none of, or a Suite without a Judge
    baseline_judge_mean: float | None = None
    candidate_judge_mean: float | None = None

    @property
    def global_delta(self) -> float:
        return self.candidate_accuracy - self.baseline_accuracy

    @property
    def judge_mean_delta(self) -> float | None:
        """The Candidate run's Judge mean minus the Baseline's, unavailable unless both have one."""
        if self.baseline_judge_mean is None or self.candidate_judge_mean is None:
            return None
        return self.candidate_judge_mean - self.baseline_judge_mean

    @property
    def delta_per_category(self) -> dict[Category, float]:
        return {category: scores.delta for category, scores in self.categories.items()}


class GateStatus(StrEnum):
    """The outcome of comparing a Candidate run with its Baseline. A Run alone has none."""

    OK = "ok"
    WARNING = "warning"
    CRITICAL = "critical"


# ======================================


# ========== RUN SUMMARY ================
class RunSummary(BaseModel):
    """A stored Run without its cases, as Run history lists it."""

    id: UUID
    timestamp: datetime
    model: str
    prompt_version: int
    prompt_hash: str
    accuracy: float
    # The mean of the Judge's scores over the cases it scored; None when it scored none
    judge_mean: float | None
    avg_latency_ms: float | None
    # False for an Incomplete run, whose accuracy covers only the cases scored before it stopped
    complete: bool = True


# ======================================
