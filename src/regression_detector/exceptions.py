"""The project's error vocabulary, under a single root.

Clients and repositories translate library errors (httpx, pydantic,
SQLAlchemy) into these, so callers handle one set of exceptions whatever
provider or library sits underneath.
"""


class RegressionDetectorError(Exception):
    """Root of every error the project raises on purpose."""


class UsageError(RegressionDetectorError):
    """The command can't run as asked: the fix is in its arguments, the settings or the Suite's files."""


class ConfigurationError(UsageError):
    """The settings are invalid, so nothing can start."""


class SuiteFileError(UsageError):
    """A Suite's file is missing or malformed: its suite.yaml, Golden dataset, prompt, variant.yaml or Baseline."""


class OutdatedBaselineError(RegressionDetectorError):
    """The Baseline file has a schema this version of the gate doesn't read, so only a Promotion replaces it."""

    def __init__(self, path: str, schema_version: object) -> None:
        super().__init__(f"{path} has Baseline schema version {schema_version}, which this version of the gate doesn't read.")
        self.schema_version = schema_version


class InvalidOutputError(RegressionDetectorError):
    """The LLM answered, but its answer does not parse into the requested schema."""


class InfrastructureError(RegressionDetectorError):
    """An external system failed, so there is no result to judge."""


class LLMTransportError(InfrastructureError):
    """The LLM provider could not be reached, or refused the call."""


class NotificationError(InfrastructureError):
    """An alert could not be delivered."""


class RunHistoryError(InfrastructureError):
    """Run history's database could not be reached, or failed a query."""


class RunHistoryNotMigratedError(RunHistoryError):
    """Run history's database is not at the latest migration, so its tables may not be the ones the code expects."""
