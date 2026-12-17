"""The use cases: the CLI's only way into the system.

Each returns a typed summary. The domain types a summary carries and the CLI
names are re-exported here, so the CLI never imports the domain itself.
"""

from ..domain.baseline_gate import BaselineComparison, PromotionReason
from ..domain.gate import GateDecision, Signal, TriggeredSignal
from ..domain.models import CaseDiff, CaseOutcome, CategoryDelta, Footprint, FootprintDelta, GateStatus, RunDiff, RunSummary
from ..domain.promotion import PromotionRefusal
from ..domain.records import RunRecord
from .history import check_drift, list_runs, upgrade_run_history
from .promotion import promote
from .promotion_drift import PromotionDrift, PromotionDriftRequest
from .provider_drift import ProviderDrift, ProviderDriftRequest
from .suite_gate import SuiteGate, SuiteGateObserver, SuiteGateRequest
from .summaries import (
    Alert,
    CaseProgress,
    DriftCheck,
    GateReports,
    PromotionDriftSummary,
    PromotionSummary,
    ProviderDriftSummary,
    SuiteEvaluationStart,
    SuiteGateSummary,
)

__all__ = [
    "Alert",
    "BaselineComparison",
    "CaseDiff",
    "CaseOutcome",
    "CaseProgress",
    "CategoryDelta",
    "DriftCheck",
    "Footprint",
    "FootprintDelta",
    "GateDecision",
    "GateReports",
    "GateStatus",
    "PromotionDrift",
    "PromotionDriftRequest",
    "PromotionDriftSummary",
    "PromotionReason",
    "PromotionRefusal",
    "PromotionSummary",
    "ProviderDrift",
    "ProviderDriftRequest",
    "ProviderDriftSummary",
    "RunDiff",
    "RunRecord",
    "RunSummary",
    "Signal",
    "SuiteEvaluationStart",
    "SuiteGate",
    "SuiteGateObserver",
    "SuiteGateRequest",
    "SuiteGateSummary",
    "TriggeredSignal",
    "check_drift",
    "list_runs",
    "promote",
    "upgrade_run_history",
]
