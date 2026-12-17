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
    "OLLAMA_HOST": "LLM__OLLAMA_HOST",
    "SLACK_WEBHOOK_URL": "SLACK__WEBHOOK_URL",
}
# Variables that named a model, which a Suite's files declare now: the Variant's in variant.yaml, the Judge's in suite.yaml
MODEL_VARIABLES = ("OLLAMA_MODEL", "LLM__MODEL", "JUDGE_MODEL", "JUDGE__MODEL")
# Variables of the moving-average drift over Run history, which Promotion drift replaced: suite.yaml declares its policy
DRIFT_VARIABLES = ("DRIFT_WINDOW", "DRIFT_THRESHOLD")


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
    """The providers the Variant and the Judge run on, and the Variant's calls. Their models are declared in the Suite's
    files: the Variant's in variant.yaml, the Judge's in suite.yaml."""

    ollama_host: AnyHttpUrl = AnyHttpUrl("http://127.0.0.1:11434")
    # Needed only by a Variant or a Judge whose provider is anthropic
    anthropic_api_key: SecretStr | None = None
    # How long one of the Variant's calls may take
    timeout_seconds: float = Field(default=120, gt=0)
    # The most of the Variant's calls a Run has in flight at once, counting every repeat of every case
    concurrency: int = Field(default=8, ge=1)
    # A call of the Variant's or the Judge's that failed for a reason that may pass (a timeout, a dropped connection,
    # HTTP 408, 429 or 5xx) is made again up to this many times, waiting a backoff that starts at the base delay and
    # doubles up to the cap. A provider's Retry-After replaces the backoff; one longer than the cap stops the retries.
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
    """The Judge's runtime knobs. Its provider and model are what the Suite measures with, so suite.yaml declares them."""

    # How long one of the Judge's calls may take
    timeout_seconds: float = Field(default=120, gt=0)
    # The most of the Judge's calls a Run has in flight at once, apart from the Variant's
    concurrency: int = Field(default=8, ge=1)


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

    @model_validator(mode="before")
    @classmethod
    def _empty_means_default(cls, data: Any) -> Any:
        return _drop_empty(data)


@cache
def get_settings() -> Settings:
    """The settings, built once: environment variables first, then .env."""
    return Settings()


def variables_no_longer_read() -> dict[str, str]:
    """Each variable no longer read that is still set in the environment or .env, mapped to what replaced it.

    Settings ignores them, so an upgraded .env would otherwise fall back to the
    defaults, or lose a model or a drift setting it named, without a word.
    """
    values = {**dotenv_values(ENV_FILE), **os.environ}
    present = {name.upper() for name, value in values.items() if value}
    replaced = (
        {old: f"set {new} instead" for old, new in RENAMED_VARIABLES.items()}
        | dict.fromkeys(
            MODEL_VARIABLES,
            "a Suite declares its Variant's model in variant.yaml, and its Judge's provider and model in suite.yaml",
        )
        | dict.fromkeys(
            DRIFT_VARIABLES,
            "a Suite declares the window and the threshold of its Promotion drift in suite.yaml, under promotion_drift",
        )
    )
    return {name: replacement for name, replacement in replaced.items() if name in present}
