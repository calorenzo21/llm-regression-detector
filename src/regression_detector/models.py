from __future__ import annotations
from pydantic import BaseModel
from datetime import datetime
from enum import StrEnum
from typing import TypedDict
from decimal import Decimal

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
# ======================================

# ======= CLASSIFIER OUTPUT ============
class Category(StrEnum):
    BILLING="billing"
    TECHNICAL="technical"
    ACCOUNT="account"
    GENERAL="general"

    @staticmethod
    def label_es(category: str) -> str:
        return LABEL_ES[category]

LABEL_ES: dict[Category, str] = {
    Category.BILLING: "facturación",
    Category.TECHNICAL: "técnico",
    Category.ACCOUNT: "cuenta",
    Category.GENERAL: "general"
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

# ========== DATASET CASE ================
class Difficulty(StrEnum):
    EASY = 'easy'
    MEDIUM = 'medium'
    HARD = 'hard'

class DatasetCase(BaseModel):
    id: str
    email: str
    expected_category: Category
    expected_summary: str
    expected_difficulty: Difficulty
    notes: str = ""
# ======================================

# ========== CASE RESULT ================
class CaseResult(BaseModel):
    id: str
    expected_category: Category
    predicted_category: Category
    success: bool
    difficulty: Difficulty        
# ======================================