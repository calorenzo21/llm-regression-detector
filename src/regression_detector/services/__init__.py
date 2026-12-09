"""The use cases: the CLI's only way into the system.

Each returns a typed summary. The domain types a summary carries and the CLI
names are re-exported here, so the CLI never imports the domain itself.
"""

from ..domain.models import GateStatus, RunSummary
from .gate import Gate, GateObserver, GateRequest
from .history import check_drift, export_last_run, list_runs
from .summaries import (
    AlertResult,
    CaseProgress,
    Comparison,
    DriftCheck,
    EvaluationStart,
    ExportedBaseline,
    GateOutcome,
    GateSummary,
    RunMetrics,
)

__all__ = [
    "AlertResult",
    "CaseProgress",
    "Comparison",
    "DriftCheck",
    "EvaluationStart",
    "ExportedBaseline",
    "Gate",
    "GateObserver",
    "GateOutcome",
    "GateRequest",
    "GateStatus",
    "GateSummary",
    "RunMetrics",
    "RunSummary",
    "check_drift",
    "export_last_run",
    "list_runs",
]
