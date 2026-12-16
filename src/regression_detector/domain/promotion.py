"""Promotion: when a Candidate run may become its Suite's Baseline."""

from enum import StrEnum

from .models import GateStatus
from .records import GatedRun, SuiteRecord, VariantRecord


class PromotionRefusal(StrEnum):
    """Why a Candidate run can't become its Suite's Baseline."""

    # A provider failure stopped the Run before every case was scored, so the gate decided nothing
    INCOMPLETE = "incomplete"
    # The Run measured an older version of the Suite: its Golden dataset or Scorers changed since
    STALE = "stale"
    # The Run evaluated another Variant than the one the Suite declares, which is the one main ships
    OTHER_VARIANT = "other_variant"
    # The gate blocked the Run, and Promotion must not bypass the gate
    CRITICAL = "critical"


def promotion_refusal(run: GatedRun, suite: SuiteRecord, variant: VariantRecord) -> PromotionRefusal | None:
    """Why `run` can't become the Baseline of `suite`, as it is now with its declared `variant`, or None when it can.

    An Incomplete run is refused first: it lacks cases, and no gate decided on
    it. A stale Run comes next: its Gate status compared it with a Baseline
    of what the Suite no longer measures. Then a Run of another Variant,
    whatever its Gate status, so the Baseline always describes the Variant
    the Suite declares.
    """
    if not run.candidate.complete:
        return PromotionRefusal.INCOMPLETE
    if run.candidate.suite.version != suite.version:
        return PromotionRefusal.STALE
    if run.candidate.variant.fingerprint != variant.fingerprint:
        return PromotionRefusal.OTHER_VARIANT
    if run.status is GateStatus.CRITICAL:
        return PromotionRefusal.CRITICAL
    return None
