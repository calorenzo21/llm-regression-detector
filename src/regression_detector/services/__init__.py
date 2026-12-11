"""The use cases: the CLI's only way into the system.

Each returns a typed summary. The domain types a summary carries and the CLI
names are re-exported here, so the CLI never imports the domain itself.
"""

from ..domain.models import CaseDiff, GateStatus, RunSummary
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
    "CaseDiff",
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
    "RunMetrics",
    "RunSummary",
    "WrittenBaseline",
    "check_drift",
    "list_runs",
    "upgrade_run_history",
    "write_last_run_as_baseline",
]
