"""The project's error vocabulary, under a single root.

Clients and repositories translate library errors (the Anthropic SDK,
httpx2, pydantic, SQLAlchemy) into these, so callers handle one set of
exceptions whatever provider or library sits underneath.
"""


class RegressionDetectorError(Exception):
    """Root of every error the project raises on purpose."""


class UsageError(RegressionDetectorError):
    """The command can't run as asked: the fix is in its arguments, the settings or the Suite's files."""


class ConfigurationError(UsageError):
    """The settings are invalid, so nothing can start."""


class SuiteFileError(UsageError):
    """A Suite's file is missing or malformed: its suite.yaml, Golden dataset, prompt, variant.yaml or Baseline."""


class RunFileError(UsageError):
    """The Run file handed to promote is missing, or isn't a JSON report the gate wrote."""


class GitHistoryError(UsageError):
    """The git history of a Suite's file can't be read: it isn't in a git repository, the clone is shallow, or git
    can't run."""


class InfrastructureError(RegressionDetectorError):
    """An external system failed, so there is no result to judge."""


class LLMTransportError(InfrastructureError):
    """The LLM provider could not be reached, or refused the call."""


class UnfinishedAnswerError(InfrastructureError):
    """The model stopped before it finished its answer for a reason outside the Variant, such as the adapter's token
    budget, so the answer can't count as a vote."""


class IncompleteRunError(InfrastructureError):
    """A provider failure stopped the Run before every case was scored, so there is no gate decision."""


class ReportError(InfrastructureError):
    """A report could not be written where it was asked for."""


class BaselineWriteError(InfrastructureError):
    """The Baseline file could not be written where its Suite keeps it."""


class NotificationError(InfrastructureError):
    """An alert could not be delivered."""


class RunHistoryError(InfrastructureError):
    """Run history's database could not be reached, or failed a query."""


class RunHistoryNotMigratedError(RunHistoryError):
    """Run history's database is not at the latest migration, so its tables may not be the ones the code expects."""
