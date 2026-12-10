from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import TypedDict
from uuid import UUID

from pydantic import BaseModel, Field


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

    @staticmethod
    def label_es(category: Category) -> str:
        return LABEL_ES[category]


LABEL_ES: dict[Category, str] = {
    Category.BILLING: "facturación",
    Category.TECHNICAL: "técnico",
    Category.ACCOUNT: "cuenta",
    Category.GENERAL: "general",
}


class ClassifierOutput(BaseModel):
    category: Category
    summary: str


# ======================================


# ======= MESSAGES ============
class Messages(TypedDict):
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
    expected_difficulty: Difficulty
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
class CaseResult(BaseModel):
    case_id: str
    run_id: UUID
    expected_category: Category
    predicted_category: Category
    expected_summary: str
    predicted_summary: str
    success: bool
    difficulty: Difficulty
    latency_ms: float | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    summary_score: int | None = None


class EvalRun(BaseModel):
    id: UUID
    timestamp: datetime
    model: str
    prompt_version: int
    prompt_hash: str
    dataset_version: str
    judge_model: str | None = None
    result_cases: list[CaseResult]


# ======================================


# ========== DIFF RESULT ================
class CaseDiff(BaseModel):
    prev: CaseResult
    current: CaseResult


class RunDiff(BaseModel):
    regressions_list: list[CaseDiff]
    improvements_list: list[CaseDiff]
    global_delta: float
    delta_per_category: dict[Category, float]
    summary_score_delta: float | None = None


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
