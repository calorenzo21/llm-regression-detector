"""Settings, read once from the environment and .env, and the gate's threshold policy.

This module is the only code that reads the environment. The CLI builds
`Settings` through `get_settings()` and hands each value to the code that
needs it, so every other module stays testable without touching os.environ.
"""

import os
from dataclasses import dataclass
from functools import cache
from typing import Any

from dotenv import dotenv_values
from pydantic import AnyHttpUrl, BaseModel, ConfigDict, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from .models import RunDiff, RunStatus

ENV_FILE = ".env"

# Variables read before the settings had groups, and the names that replaced them
RENAMED_VARIABLES = {
    "OLLAMA_MODEL": "LLM__MODEL",
    "OLLAMA_HOST": "LLM__OLLAMA_HOST",
    "JUDGE_MODEL": "JUDGE__MODEL",
    "SLACK_WEBHOOK_URL": "SLACK__WEBHOOK_URL",
}


def _drop_empty(data: Any) -> Any:
    """An empty variable means "use the default", as in `.env.example`."""
    if isinstance(data, dict):
        return {key: value for key, value in data.items() if value != ""}
    return data


class _Group(BaseModel):
    model_config = ConfigDict(frozen=True)

    @model_validator(mode="before")
    @classmethod
    def _empty_means_default(cls, data: Any) -> Any:
        return _drop_empty(data)


class LLMSettings(_Group):
    """The LLM that runs the classifier."""

    model: str = "qwen2.5:7b"
    ollama_host: AnyHttpUrl = AnyHttpUrl("http://127.0.0.1:11434")
    timeout_seconds: float = Field(default=120, gt=0)

    @field_validator("ollama_host", mode="before")
    @classmethod
    def _assume_http(cls, value: Any) -> Any:
        """Accept a bare host:port, as Ollama's own OLLAMA_HOST does."""
        if isinstance(value, str) and "://" not in value:
            return f"http://{value}"
        return value


class JudgeSettings(_Group):
    """The Judge's own knobs. It runs on the LLM group's provider."""

    model: str | None = None
    timeout_seconds: float = Field(default=120, gt=0)


class DBSettings(_Group):
    """Run history. Only SQLite until Run history moves to SQLAlchemy."""

    url: str = "sqlite:///results/eval.db"

    @field_validator("url")
    @classmethod
    def _must_be_sqlite(cls, value: str) -> str:
        if not value.startswith("sqlite:///") or value == "sqlite:///":
            raise ValueError("must be a SQLite URL such as sqlite:///results/eval.db")
        return value

    @property
    def sqlite_path(self) -> str:
        return self.url.removeprefix("sqlite:///")


class SlackSettings(_Group):
    webhook_url: SecretStr | None = None

    @field_validator("webhook_url")
    @classmethod
    def _must_be_http_url(cls, value: SecretStr | None) -> SecretStr | None:
        if value is not None and not value.get_secret_value().startswith(("https://", "http://")):
            raise ValueError("must be an http(s) URL")
        return value


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ENV_FILE,
        env_nested_delimiter="__",
        frozen=True,
        extra="ignore",
    )

    llm: LLMSettings = Field(default_factory=LLMSettings)
    judge: JudgeSettings = Field(default_factory=JudgeSettings)
    db: DBSettings = Field(default_factory=DBSettings)
    slack: SlackSettings = Field(default_factory=SlackSettings)

    # Flat names kept from before the groups existed. They move into each
    # Suite's suite.yaml once Suites exist, and leave the environment then.
    warning_threshold: float = Field(default=0.03, ge=0, le=1)
    critical_threshold: float = Field(default=0.08, ge=0, le=1)
    category_critical_threshold: float = Field(default=0.25, ge=0, le=1)
    drift_window: int = Field(default=7, ge=1)
    drift_threshold: float = Field(default=0.85, ge=0, le=1)

    @model_validator(mode="before")
    @classmethod
    def _empty_means_default(cls, data: Any) -> Any:
        return _drop_empty(data)

    @property
    def thresholds(self) -> "Thresholds":
        return Thresholds(
            warning=self.warning_threshold,
            critical=self.critical_threshold,
            category_critical=self.category_critical_threshold,
        )

    @property
    def drift(self) -> "DriftConfig":
        return DriftConfig(window=self.drift_window, threshold=self.drift_threshold)


@cache
def get_settings() -> Settings:
    """The settings, built once: environment variables first, then .env."""
    return Settings()


def renamed_variables_in_use() -> dict[str, str]:
    """Each renamed variable still set in the environment or .env, mapped to its new name.

    Settings ignores the old names, so an upgraded .env would otherwise fall
    back to the defaults without a word.
    """
    values = {**dotenv_values(ENV_FILE), **os.environ}
    present = {name.upper() for name, value in values.items() if value}
    return {old: new for old, new in RENAMED_VARIABLES.items() if old in present}


@dataclass(frozen=True)
class Thresholds:
    # Deltas as fractions (0.03 = 3 percentage points)
    warning: float
    critical: float
    # A single category's drop that counts as a collapse even when overall accuracy rises
    category_critical: float


@dataclass(frozen=True)
class DriftConfig:
    window: int
    threshold: float


def classify_status(diff: RunDiff, thresholds: Thresholds) -> RunStatus:
    """Política de severidad de un diff.

    Reglas (en orden de prioridad):
    1. CRITICAL si el delta global cae más que `critical`.
    2. CRITICAL si UNA categoría cae más que `category_critical` — un delta
       global positivo puede esconder el colapso de una categoría entera
       (lección del demo A: +2.5 global con general en -40).
    3. WARNING si el delta global cae más que `warning`.
    4. WARNING si hay CUALQUIER regresión, aunque el neto sea positivo (churn).
    5. OK en el resto.
    """
    t = thresholds

    if diff.global_delta <= -t.critical:
        return RunStatus.CRITICAL
    if any(delta <= -t.category_critical for delta in diff.delta_per_category.values()):
        return RunStatus.CRITICAL
    if diff.global_delta <= -t.warning:
        return RunStatus.WARNING
    if diff.regressions_list:
        return RunStatus.WARNING
    return RunStatus.OK
