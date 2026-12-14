"""The use cases: the CLI's only way into the system.

Each returns a typed summary. The domain types a summary carries and the CLI
names are re-exported here, so the CLI never imports the domain itself.
"""

from ..domain.baseline_gate import PromotionReason
from ..domain.gate import GateDecision, Signal, TriggeredSignal
from ..domain.models import CaseDiff, CategoryDelta, GateStatus, RunDiff, RunSummary
from ..domain.records import RunRecord
from ..reporting.html import describe_signal
from .gate import Gate, GateObserver, GateRequest
from .history import check_drift, list_runs, upgrade_run_history, write_last_run_as_baseline
from .suite_gate import SuiteGate, SuiteGateObserver, SuiteGateRequest
from .summaries import (
    AlertResult,
    CaseProgress,
    Comparison,
    DriftCheck,
    EvaluationStart,
    GateOutcome,
    GateReports,
    GateSummary,
    RunMetrics,
    SuiteEvaluationStart,
    SuiteGateSummary,
    WrittenBaseline,
)

__all__ = [
    "AlertResult",
    "CaseDiff",
    "CaseProgress",
    "CategoryDelta",
    "Comparison",
    "DriftCheck",
    "EvaluationStart",
    "Gate",
    "GateDecision",
    "GateObserver",
    "GateOutcome",
    "GateReports",
    "GateRequest",
    "GateStatus",
    "GateSummary",
    "PromotionReason",
    "RunDiff",
    "RunMetrics",
    "RunRecord",
    "RunSummary",
    "Signal",
    "SuiteEvaluationStart",
    "SuiteGate",
    "SuiteGateObserver",
    "SuiteGateRequest",
    "SuiteGateSummary",
    "TriggeredSignal",
    "WrittenBaseline",
    "check_drift",
    "describe_signal",
    "list_runs",
    "upgrade_run_history",
    "write_last_run_as_baseline",
]
