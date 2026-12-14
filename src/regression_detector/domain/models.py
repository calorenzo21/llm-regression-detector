from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import TypedDict
from uuid import UUID

from pydantic import AliasChoices, BaseModel, Field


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
class CaseOutcome(BaseModel):
    """How one case of a Run came out: what the Baseline file records of it, and all the gate compares."""

    case_id: str
    expected_category: Category
    predicted_category: Category
    success: bool
    difficulty: Difficulty


class CaseResult(CaseOutcome):
    """Everything a Run measured of one case."""

    run_id: UUID
    expected_summary: str
    predicted_summary: str
    latency_ms: float | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    summary_score: int | None = None


class Run(BaseModel):
    id: UUID
    timestamp: datetime
    model: str
    prompt_version: int
    prompt_hash: str
    # The Golden dataset's Dataset.hash. Baselines written before the rename call it
    # dataset_version, as the committed one does until its next Promotion
    dataset_hash: str = Field(validation_alias=AliasChoices("dataset_hash", "dataset_version"))
    judge_model: str | None = None
    # What a Run of a Suite measured and evaluated, and the commit it ran on.
    # None for the Runs of run and compare-baseline, which predate Suites.
    suite: str | None = None
    suite_version: str | None = None
    variant_fingerprint: str | None = None
    provider: str | None = None
    source_commit: str | None = None
    result_cases: list[CaseResult]


# ======================================


# ========== DIFF RESULT ================
class CaseDiff(BaseModel):
    """One case that flipped between the Baseline and the Candidate run, with each Run's outcome."""

    baseline: CaseOutcome
    candidate: CaseOutcome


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


class RunDiff(BaseModel):
    regressions: list[CaseDiff]
    improvements: list[CaseDiff]
    baseline_accuracy: float
    candidate_accuracy: float
    categories: dict[Category, CategoryDelta]
    summary_score_delta: float | None = None

    @property
    def global_delta(self) -> float:
        return self.candidate_accuracy - self.baseline_accuracy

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
    avg_summary_score: float | None
    avg_latency_ms: float | None


# ======================================
