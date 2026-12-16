"""Settings, read once from the environment and .env.

This module is the only code that reads the environment. The CLI builds
`Settings` through `get_settings()` and hands each value to the code that
needs it, so every other module stays testable without touching os.environ.
"""

import os
from functools import cache
from typing import Any

from dotenv import dotenv_values
from pydantic import AnyHttpUrl, BaseModel, ConfigDict, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import make_url
from sqlalchemy.exc import ArgumentError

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

    # The Judge's model when JUDGE__MODEL is empty: the classifier runs on the model its Variant declares
    model: str = "qwen2.5:7b"
    ollama_host: AnyHttpUrl = AnyHttpUrl("http://127.0.0.1:11434")
    # Needed only by a Variant whose provider is anthropic
    anthropic_api_key: SecretStr | None = None
    timeout_seconds: float = Field(default=120, gt=0)
    # The most calls a Run has in flight at once, counting every repeat of every case
    concurrency: int = Field(default=8, ge=1)
    # A call that failed for a reason that may pass (a timeout, a dropped connection, HTTP 408, 429 or 5xx) is made
    # again up to this many times, waiting a backoff that starts at the base delay and doubles up to the cap. A
    # provider's Retry-After replaces the backoff; one longer than the cap stops the retries.
    max_retries: int = Field(default=3, ge=0)
    retry_base_delay_seconds: float = Field(default=1, ge=0)
    retry_max_delay_seconds: float = Field(default=60, ge=0)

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


# The URL schemes whose drivers are installed: SQLite's built-in one, and psycopg 3
DB_SCHEMES = ("sqlite", "sqlite+pysqlite", "postgresql", "postgresql+psycopg")


class DBSettings(_Group):
    """Run history: a SQLite file by default, or a Postgres database by changing only the URL."""

    url: str = "sqlite:///results/eval.db"

    @field_validator("url")
    @classmethod
    def _must_be_sqlite_or_postgres(cls, value: str) -> str:
        try:
            url = make_url(value)
        except ArgumentError:
            url = None
        if url is None or url.drivername not in DB_SCHEMES or not url.database:
            raise ValueError(
                "must be a SQLite or Postgres URL, such as sqlite:///results/eval.db "
                "or postgresql+psycopg://user:password@host:5432/database"
            )
        return value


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

    # Flat names kept from before the groups existed
    drift_window: int = Field(default=7, ge=1)
    drift_threshold: float = Field(default=0.85, ge=0, le=1)

    @model_validator(mode="before")
    @classmethod
    def _empty_means_default(cls, data: Any) -> Any:
        return _drop_empty(data)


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
