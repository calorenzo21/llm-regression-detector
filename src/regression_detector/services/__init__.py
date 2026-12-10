"""The use cases: the CLI's only way into the system.

Each returns a typed summary. The domain types a summary carries and the CLI
names, and the Run history the use cases take, are re-exported here, so the
CLI never imports the domain or the repositories itself.
"""

from ..domain.models import GateStatus, RunSummary
from ..repositories.run_history import RunHistory
from .gate import Gate, GateObserver, GateRequest
from .history import check_drift, list_runs, upgrade_run_history, write_last_run_as_baseline
from .summaries import (
    AlertResult,
    CaseProgress,
    Comparison,
    DriftCheck,
    EvaluationStart,
    GateOutcome,
    GateSummary,
    RunMetrics,
    WrittenBaseline,
)

__all__ = [
    "AlertResult",
    "CaseProgress",
    "Comparison",
    "DriftCheck",
    "EvaluationStart",
    "Gate",
    "GateObserver",
    "GateOutcome",
    "GateRequest",
    "GateStatus",
    "GateSummary",
    "RunHistory",
    "RunMetrics",
    "RunSummary",
    "WrittenBaseline",
    "check_drift",
    "list_runs",
    "upgrade_run_history",
    "write_last_run_as_baseline",
]
