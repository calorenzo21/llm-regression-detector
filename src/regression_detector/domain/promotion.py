"""Promotion: when a Candidate run may become its Suite's Baseline."""

from enum import StrEnum

from .models import GateStatus
from .records import GatedRun, SuiteRecord


class PromotionRefusal(StrEnum):
    """Why a Candidate run can't become its Suite's Baseline."""

    # The Run measured an older version of the Suite: its Golden dataset or Scorers changed since
    STALE = "stale"
    # The gate blocked the Run, and Promotion must not bypass the gate
    CRITICAL = "critical"


def promotion_refusal(run: GatedRun, suite: SuiteRecord) -> PromotionRefusal | None:
    """Why `run` can't become the Baseline of `suite`, as it is now, or None when it can.

    A stale Run is refused first: its Gate status compared it with a Baseline
    of what the Suite no longer measures.
    """
    if run.candidate.suite.version != suite.version:
        return PromotionRefusal.STALE
    if run.status is GateStatus.CRITICAL:
        return PromotionRefusal.CRITICAL
    return None
