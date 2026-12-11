"""The project's error vocabulary, under a single root.

Clients and repositories translate library errors (httpx, pydantic,
SQLAlchemy) into these, so callers handle one set of exceptions whatever
provider or library sits underneath.
"""


class RegressionDetectorError(Exception):
    """Root of every error the project raises on purpose."""


class ConfigurationError(RegressionDetectorError):
    """The settings are invalid, so nothing can start."""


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
